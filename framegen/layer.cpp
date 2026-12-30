// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

// A Vulkan layer that shows an extra frame between every two of a game. The program draws into
// images of this layer instead of the display's. A thread of its own makes the frame between the
// last two and shows both, half a frame apart. A layer sits between a program and the graphics
// driver, so neither engine has to know about it.

#include <array>
#include <atomic>
#include <condition_variable>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <shared_mutex>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x00000002
#endif
#define FRAMEGEN_EXPORT extern "C" __declspec(dllexport)
#else
#define FRAMEGEN_EXPORT extern "C" __attribute__((visibility("default")))
#endif

#include "counter.h"
#include "generator.h"
#include "pace.h"
#include <vulkan/vk_layer.h>

namespace framegen {

static void Log(const char* format, ...) {
    static std::mutex mutex;
    static std::FILE* const file = [] {
#ifdef _WIN32
        const wchar_t* path = _wgetenv(L"PS4_RUNTIME_FRAMEGEN_LOG"); // Any letter may be in it
        return path ? _wfopen(path, L"w") : nullptr;
#else
        const char* path = std::getenv("PS4_RUNTIME_FRAMEGEN_LOG");
        return path ? std::fopen(path, "w") : nullptr;
#endif
    }();
    if (!file) {
        return;
    }
    std::scoped_lock lk{mutex};
    va_list arguments;
    va_start(arguments, format);
    std::vfprintf(file, format, arguments);
    va_end(arguments);
    std::fputc('\n', file);
    std::fflush(file);
}

static void Require(VkResult result, const char* what) {
    if (result != VK_SUCCESS) {
        throw std::runtime_error(std::string{what} + " failed: " + std::to_string(result));
    }
}

/// Lets a measurement stop and start the making of frames while the game runs: 0 in the file stops it.
class Switch {
public:
    bool IsOn() {
        if (const auto now = Clock::now(); now >= next_look) {
            next_look = now + std::chrono::milliseconds{250};
            Look();
        }
        return is_on;
    }

private:
    void Look() {
#ifdef _WIN32
        const wchar_t* path = _wgetenv(L"PS4_RUNTIME_FRAMEGEN_SWITCH");
        std::FILE* const file = path ? _wfopen(path, L"r") : nullptr;
#else
        const char* path = std::getenv("PS4_RUNTIME_FRAMEGEN_SWITCH");
        std::FILE* const file = path ? std::fopen(path, "r") : nullptr;
#endif
        if (file) {
            if (const int first = std::fgetc(file); first != EOF) { // Empty while it is written
                is_on = first != '0';
            }
            std::fclose(file);
        }
    }

    Clock::time_point next_look{};
    bool is_on{true};
};

static double RefreshRate() {
    if (const char* given = std::getenv("PS4_RUNTIME_FRAMEGEN_REFRESH")) {
        return std::atof(given);
    }
#ifdef _WIN32
    DEVMODEW mode{};
    mode.dmSize = sizeof(mode);
    if (EnumDisplaySettingsW(nullptr, ENUM_CURRENT_SETTINGS, &mode) && mode.dmDisplayFrequency > 1) {
        return mode.dmDisplayFrequency;
    }
#endif
    return 0.0;
}

/// Sleeps until a point in time, to a fraction of a millisecond.
class Sleeper {
public:
#ifdef _WIN32
    Sleeper()
        : timer{CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                       TIMER_ALL_ACCESS)} {}
    ~Sleeper() {
        if (timer) {
            CloseHandle(timer);
        }
    }
    void Until(Clock::time_point when) const {
        const auto left =
            std::chrono::duration_cast<std::chrono::nanoseconds>(when - Clock::now()).count();
        LARGE_INTEGER due;
        due.QuadPart = -(left - 300'000) / 100; // Wakes up a little early
        if (due.QuadPart < 0) {
            if (timer && SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE)) {
                WaitForSingleObject(timer, INFINITE);
            } else {
                Sleep(static_cast<DWORD>(left / 1'000'000));
            }
        }
        while (Clock::now() < when) {
            YieldProcessor();
        }
    }

private:
    HANDLE timer;
#else
    void Until(Clock::time_point when) const {
        std::this_thread::sleep_until(when);
    }
#endif
};

/// Wakes a thread at a point in time, or before when something happens.
class Alarm {
public:
#ifdef _WIN32
    Alarm()
        : timer{CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                       TIMER_ALL_ACCESS)},
          rung{CreateEventW(nullptr, FALSE, FALSE, nullptr)} {}
    ~Alarm() {
        for (const HANDLE handle : {timer, rung}) {
            if (handle) {
                CloseHandle(handle);
            }
        }
    }
    void Ring() const {
        SetEvent(rung);
    }
    void Wait(std::optional<Clock::time_point> until) const {
        const std::array<HANDLE, 2> both{rung, timer};
        DWORD count = 1;
        DWORD limit = INFINITE;
        if (until) {
            const auto left =
                std::chrono::duration_cast<std::chrono::nanoseconds>(*until - Clock::now()).count();
            LARGE_INTEGER due;
            due.QuadPart = -(left / 100);
            if (due.QuadPart >= 0) {
                return;
            }
            if (timer && SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE)) {
                count = 2;
            } else {
                limit = static_cast<DWORD>(left / 1'000'000);
            }
        }
        WaitForMultipleObjects(count, both.data(), FALSE, limit);
    }

private:
    HANDLE timer;
    HANDLE rung;
#else
    void Ring() {
        {
            std::scoped_lock lk{mutex};
            is_rung = true;
        }
        rung.notify_one();
    }
    void Wait(std::optional<Clock::time_point> until) {
        std::unique_lock lk{mutex};
        const auto is_ready = [this] { return is_rung; };
        if (until) {
            rung.wait_until(lk, *until, is_ready);
        } else {
            rung.wait(lk, is_ready);
        }
        is_rung = false;
    }

private:
    std::mutex mutex;
    std::condition_variable rung;
    bool is_rung{};
#endif
};

struct InstanceData {
    VkInstance handle{};
    PFN_vkGetInstanceProcAddr get{};
    PFN_vkDestroyInstance destroy{};
    PFN_vkGetPhysicalDeviceMemoryProperties memory{};
    PFN_vkGetPhysicalDeviceQueueFamilyProperties families{};
    PFN_vkGetPhysicalDeviceFormatProperties formats{};
    PFN_vkGetPhysicalDeviceSurfaceCapabilitiesKHR capabilities{};
    PFN_vkGetPhysicalDeviceSurfacePresentModesKHR present_modes{};
};

/// Vulkan wants only one thread at a time to use a queue. The program sees to that among its own
/// threads; this lock adds ours.
struct QueueData {
    std::uint32_t family{};
    std::mutex mutex;
};

class Screen;

struct DeviceData {
    VkDevice handle{};
    VkPhysicalDevice physical{};
    std::shared_ptr<InstanceData> instance;
    PFN_vkGetDeviceProcAddr get{};
    PFN_vkSetDeviceLoaderData set_loader_data{};
    PFN_vkGetDeviceQueue2 get_queue2{};
    PFN_vkQueueSubmit2 submit2{};
    PFN_vkQueueBindSparse bind_sparse{};
    PFN_vkAcquireNextImage2KHR acquire2{};
    Calls vk;
    VkPhysicalDeviceMemoryProperties memory{};

    std::mutex queues_mutex;
    std::map<VkQueue, std::unique_ptr<QueueData>> queues;
    VkQueue own_queue{};    ///< Where frames are made; the program's own if there is no other
    VkQueue show_queue{};   ///< Where they are shown; own_queue if there is no other
    std::uint32_t family{}; ///< Of both
    std::uint32_t own_index{};
    std::uint32_t own_count{};
    std::atomic<VkQueue> program_queue{};
    std::atomic<bool> is_usable{};

    std::shared_mutex screens_mutex;
    std::map<VkSwapchainKHR, std::shared_ptr<Screen>> screens;

    QueueData& Queue(VkQueue queue) {
        std::scoped_lock lk{queues_mutex};
        auto& entry = queues[queue];
        if (!entry) {
            entry = std::make_unique<QueueData>();
        }
        return *entry;
    }

    std::shared_ptr<Screen> Find(VkSwapchainKHR swapchain) {
        std::shared_lock lk{screens_mutex};
        const auto it = screens.find(swapchain);
        return it == screens.end() ? nullptr : it->second;
    }

    VkResult Submit(VkQueue queue, const VkSubmitInfo& info, VkFence fence) {
        std::scoped_lock lk{Queue(queue).mutex};
        return vk.QueueSubmit(queue, 1, &info, fence);
    }
};

/// Stands in for one of the program's swapchains.
class Screen {
public:
    Screen(DeviceData& device_, const VkSwapchainCreateInfoKHR& wanted)
        : device{device_}, vk{device_.vk}, extent{wanted.imageExtent}, pace{RefreshRate()} {
        try {
            Create(wanted);
        } catch (...) {
            Destroy();
            throw;
        }
        worker = std::thread{[this] { Work(); }};
    }

    ~Screen() {
        Stop();
        Destroy();
    }

    [[nodiscard]] VkSwapchainKHR Handle() const {
        return swapchain;
    }

    /// No more use of the display. Needed before the program replaces this swapchain.
    void Stop() {
        {
            std::scoped_lock lk{mutex};
            is_stopping = true;
        }
        changed.notify_all();
        alarm.Ring();
        if (worker.joinable()) {
            worker.join();
        }
    }

    VkResult Images(std::uint32_t* count, VkImage* into) const {
        const auto available = static_cast<std::uint32_t>(frames.size());
        if (!into) {
            *count = available;
            return VK_SUCCESS;
        }
        *count = std::min(*count, available);
        for (std::uint32_t i = 0; i < *count; ++i) {
            into[i] = frames[i].image;
        }
        return *count < available ? VK_INCOMPLETE : VK_SUCCESS;
    }

    VkResult Acquire(std::uint64_t timeout, VkSemaphore semaphore, VkFence fence,
                     std::uint32_t* index) {
        {
            std::unique_lock lk{mutex};
            const auto is_ready = [this] { return is_stopping || is_outdated || !free.empty(); };
            if (timeout == UINT64_MAX) {
                changed.wait(lk, is_ready);
            } else if (!changed.wait_for(
                           lk, std::chrono::nanoseconds{std::min<std::uint64_t>(timeout, 1ULL << 40)},
                           is_ready)) {
                return timeout == 0 ? VK_NOT_READY : VK_TIMEOUT;
            }
            if (is_stopping || is_outdated) {
                return VK_ERROR_OUT_OF_DATE_KHR;
            }
            *index = free.front();
            free.pop_front();
        }
        // The image is free for certain, so what the program waits for can be signaled at once.
        // On the program's queue, because the layer's may be busy with a frame.
        const VkQueue queue = device.program_queue;
        const VkSubmitInfo info{.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                                .pNext = nullptr,
                                .waitSemaphoreCount = 0,
                                .pWaitSemaphores = nullptr,
                                .pWaitDstStageMask = nullptr,
                                .commandBufferCount = 0,
                                .pCommandBuffers = nullptr,
                                .signalSemaphoreCount = semaphore ? 1u : 0u,
                                .pSignalSemaphores = &semaphore};
        return device.Submit(queue, info, fence);
    }

    VkResult Present(VkQueue queue, std::uint32_t index, std::uint32_t wait_count,
                     const VkSemaphore* waits, VkFence done) {
        const auto now = Clock::now();
        {
            // One frame may wait while another is worked on; more would only add delay.
            std::unique_lock lk{mutex};
            changed.wait(lk, [this] { return is_stopping || is_outdated || arrived.empty(); });
        }
        const std::vector<VkPipelineStageFlags> stages(wait_count,
                                                       VK_PIPELINE_STAGE_ALL_COMMANDS_BIT);
        const VkSubmitInfo info{.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                                .pNext = nullptr,
                                .waitSemaphoreCount = wait_count,
                                .pWaitSemaphores = waits,
                                .pWaitDstStageMask = stages.data(),
                                .commandBufferCount = 0,
                                .pCommandBuffers = nullptr,
                                .signalSemaphoreCount = 1,
                                .pSignalSemaphores = &frames[index].drawn};
        if (const VkResult result = device.Submit(queue, info, done); result != VK_SUCCESS) {
            return result;
        }
        VkResult result = VK_SUCCESS;
        {
            std::scoped_lock lk{mutex};
            arrived.push_back({index, now});
            if (is_outdated) {
                result = VK_ERROR_OUT_OF_DATE_KHR;
            }
        }
        alarm.Ring();
        return result;
    }

private:
    struct Frame {
        VkImage image{};
        VkDeviceMemory memory{};
        VkSemaphore drawn{};
        Generator::Picture picture{};
    };

    struct Arrival {
        std::uint32_t index;
        Clock::time_point at;
    };

    /// One use of a command buffer.
    struct Work_ {
        VkCommandBuffer commands{};
        VkFence done{};
        VkSemaphore acquired{};
        bool is_running{};
        bool is_showing{};
    };

    /// A frame on its way to the display.
    struct Due {
        VkImage image;
        bool is_made;
        Clock::time_point at;
    };

    /// What the graphics card works on: preparing a frame, and making the one before it.
    struct Job {
        Arrival arrival;
        Work_* work;
        bool can_make;
        Clock::time_point started;
    };

    /// The one worked on, the two before it, and one waiting.
    static constexpr std::uint32_t ExtraFrames = 4;

    void Create(const VkSwapchainCreateInfoKHR& wanted) {
        const auto& instance = *device.instance;
        VkSurfaceCapabilitiesKHR surface{};
        Require(instance.capabilities(device.physical, wanted.surface, &surface),
                "vkGetPhysicalDeviceSurfaceCapabilitiesKHR");
        VkSwapchainCreateInfoKHR real = wanted;
        real.minImageCount = surface.minImageCount + 2;
        if (surface.maxImageCount != 0) {
            real.minImageCount = std::min(real.minImageCount, surface.maxImageCount);
        }
        real.imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
        if ((surface.supportedUsageFlags & real.imageUsage) == 0) {
            throw std::runtime_error("the display takes no copies");
        }
        real.imageSharingMode = VK_SHARING_MODE_EXCLUSIVE;
        real.queueFamilyIndexCount = 0;
        real.pQueueFamilyIndices = nullptr;
        if (!real.pNext) {
            real.presentMode = ChooseMode(wanted);
        }
        Require(vk.CreateSwapchainKHR(device.handle, &real, nullptr, &swapchain),
                "vkCreateSwapchainKHR");
        std::uint32_t count = 0;
        Require(vk.GetSwapchainImagesKHR(device.handle, swapchain, &count, nullptr),
                "vkGetSwapchainImagesKHR");
        shown.resize(count);
        Require(vk.GetSwapchainImagesKHR(device.handle, swapchain, &count, shown.data()),
                "vkGetSwapchainImagesKHR");
        shown_ready.resize(count);
        for (VkSemaphore& semaphore : shown_ready) {
            semaphore = MakeSemaphore();
        }

        const std::uint32_t frame_count = std::max(wanted.minImageCount, 2u) + ExtraFrames;
        generator.emplace(vk, device.handle, device.memory, extent, frame_count);
        frames.resize(frame_count);
        for (std::uint32_t i = 0; i < frame_count; ++i) {
            MakeFrame(frames[i], wanted);
            free.push_back(i);
        }

        const VkCommandPoolCreateInfo pool_info{
            VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, nullptr,
            VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, device.family};
        Require(vk.CreateCommandPool(device.handle, &pool_info, nullptr, &pool),
                "vkCreateCommandPool");
        for (Work_& work : works) {
            const VkCommandBufferAllocateInfo info{
                VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, nullptr, pool,
                VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
            Require(vk.AllocateCommandBuffers(device.handle, &info, &work.commands),
                    "vkAllocateCommandBuffers");
            // The loader has to know objects that it did not create itself.
            Require(device.set_loader_data(device.handle, work.commands), "loader data");
            const VkFenceCreateInfo fence_info{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, nullptr, 0};
            Require(vk.CreateFence(device.handle, &fence_info, nullptr, &work.done),
                    "vkCreateFence");
            work.acquired = MakeSemaphore();
        }
        if (Counter::Fits(extent)) {
            MakeSign();
        }
        Log("Frame generation is on: %ux%u, format %d, %u frames, display mode %d with %u images, "
            "%.0f Hz, %u queues of its own",
            extent.width, extent.height, wanted.imageFormat, frame_count, real.presentMode, count,
            RefreshRate(), device.own_count);
    }

    /// The extra frames are timed here, so the newest frame should show as soon as it is ready.
    VkPresentModeKHR ChooseMode(const VkSwapchainCreateInfoKHR& wanted) const {
        std::array<VkPresentModeKHR, 16> modes;
        auto count = static_cast<std::uint32_t>(modes.size());
        device.instance->present_modes(device.physical, wanted.surface, &count, modes.data());
        const auto end = modes.begin() + count;
        return std::find(modes.begin(), end, VK_PRESENT_MODE_MAILBOX_KHR) != end
                   ? VK_PRESENT_MODE_MAILBOX_KHR
                   : wanted.presentMode;
    }

    VkSemaphore MakeSemaphore() const {
        const VkSemaphoreCreateInfo info{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, nullptr, 0};
        VkSemaphore semaphore{};
        Require(vk.CreateSemaphore(device.handle, &info, nullptr, &semaphore), "vkCreateSemaphore");
        return semaphore;
    }

    std::uint32_t MemoryType(const VkMemoryRequirements& needs, VkMemoryPropertyFlags wanted) const {
        for (std::uint32_t i = 0; i < device.memory.memoryTypeCount; ++i) {
            if ((needs.memoryTypeBits >> i & 1) != 0 &&
                (device.memory.memoryTypes[i].propertyFlags & wanted) == wanted) {
                return i;
            }
        }
        throw std::runtime_error("no memory for frames");
    }

    void MakeSign() {
        const VkExtent2D size = Counter::Size(extent);
        const VkBufferCreateInfo info{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                                      nullptr,
                                      0,
                                      SignBytes() * works.size(),
                                      VK_BUFFER_USAGE_TRANSFER_SRC_BIT,
                                      VK_SHARING_MODE_EXCLUSIVE,
                                      0,
                                      nullptr};
        Require(vk.CreateBuffer(device.handle, &info, nullptr, &sign), "vkCreateBuffer");
        VkMemoryRequirements needs{};
        vk.GetBufferMemoryRequirements(device.handle, sign, &needs);
        const VkMemoryAllocateInfo memory_info{
            VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, nullptr, needs.size,
            MemoryType(needs, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                  VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)};
        Require(vk.AllocateMemory(device.handle, &memory_info, nullptr, &sign_memory),
                "vkAllocateMemory");
        Require(vk.BindBufferMemory(device.handle, sign, sign_memory, 0), "vkBindBufferMemory");
        Require(vk.MapMemory(device.handle, sign_memory, 0, VK_WHOLE_SIZE, 0,
                             reinterpret_cast<void**>(&sign_pixels)),
                "vkMapMemory");
        sign_picture.resize(std::size_t{size.width} * size.height);
        Counter::Draw(sign_picture.data(), "", extent);
    }

    [[nodiscard]] VkDeviceSize SignBytes() const {
        const VkExtent2D size = Counter::Size(extent);
        return VkDeviceSize{size.width} * size.height * 4;
    }

    /// Puts the number of frames shown in the last second in the upper left corner; the
    /// PS4 engine has its own counter on the right.
    void DrawSign(const Work_& work, VkImage image) {
        ++counted;
        const auto now = Clock::now();
        if (const double passed = Milliseconds{now - counted_since}.count(); passed >= 1000.0) {
            const auto rate = static_cast<int>(std::min(counted * 1000.0 / passed + 0.5, 999.0));
            char text[Counter::Letters + 1];
            std::snprintf(text, sizeof(text), "%3d FPS SHOWN", rate);
            Counter::Draw(sign_picture.data(), text, extent);
            counted = 0;
            counted_since = now;
        }
        // The part that belongs to this work is not read by the graphics card now.
        const VkDeviceSize offset = SignBytes() * static_cast<VkDeviceSize>(&work - works.data());
        std::memcpy(sign_pixels + offset, sign_picture.data(), SignBytes());
        Move(work.commands, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
             VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        const VkExtent2D size = Counter::Size(extent);
        const VkBufferImageCopy copy{offset,
                                     0,
                                     0,
                                     {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                     {},
                                     {size.width, size.height, 1}};
        vk.CmdCopyBufferToImage(work.commands, sign, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1,
                                &copy);
    }

    void MakeFrame(Frame& frame, const VkSwapchainCreateInfoKHR& wanted) {
        const bool is_mutable = (wanted.flags & VK_SWAPCHAIN_CREATE_MUTABLE_FORMAT_BIT_KHR) != 0;
        // The program's queues and ours may be of different families.
        std::vector<std::uint32_t> families{device.family};
        {
            std::scoped_lock lk{device.queues_mutex};
            for (const auto& [_, queue] : device.queues) {
                if (std::find(families.begin(), families.end(), queue->family) == families.end()) {
                    families.push_back(queue->family);
                }
            }
        }
        const bool is_shared = families.size() > 1;
        const VkImageCreateInfo info{
            .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
            .pNext = nullptr,
            .flags = is_mutable ? VkImageCreateFlags{VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT} : 0,
            .imageType = VK_IMAGE_TYPE_2D,
            .format = wanted.imageFormat,
            .extent = {extent.width, extent.height, 1},
            .mipLevels = 1,
            .arrayLayers = 1,
            .samples = VK_SAMPLE_COUNT_1_BIT,
            .tiling = VK_IMAGE_TILING_OPTIMAL,
            .usage = wanted.imageUsage | VK_IMAGE_USAGE_SAMPLED_BIT |
                     VK_IMAGE_USAGE_TRANSFER_SRC_BIT,
            .sharingMode = is_shared ? VK_SHARING_MODE_CONCURRENT : VK_SHARING_MODE_EXCLUSIVE,
            .queueFamilyIndexCount =
                is_shared ? static_cast<std::uint32_t>(families.size()) : 0u,
            .pQueueFamilyIndices = is_shared ? families.data() : nullptr,
            .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
        };
        Require(vk.CreateImage(device.handle, &info, nullptr, &frame.image), "vkCreateImage");
        VkMemoryRequirements needs{};
        vk.GetImageMemoryRequirements(device.handle, frame.image, &needs);
        const VkMemoryAllocateInfo memory_info{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, nullptr,
                                               needs.size,
                                               MemoryType(needs, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)};
        Require(vk.AllocateMemory(device.handle, &memory_info, nullptr, &frame.memory),
                "vkAllocateMemory");
        Require(vk.BindImageMemory(device.handle, frame.image, frame.memory, 0),
                "vkBindImageMemory");
        frame.drawn = MakeSemaphore();
        generator->AddPicture(frame.picture, frame.image, wanted.imageFormat);
    }

    void Destroy() {
        for (Work_& work : works) {
            if (work.is_running) {
                vk.WaitForFences(device.handle, 1, &work.done, VK_TRUE, UINT64_MAX);
            }
        }
        if (swapchain) {
            // Presenting and the signals for the program have no fence of their own.
            for (const VkQueue queue :
                 {device.own_queue, device.show_queue, device.program_queue.load()}) {
                std::scoped_lock lk{device.Queue(queue).mutex};
                vk.QueueWaitIdle(queue);
            }
        }
        for (Work_& work : works) {
            vk.DestroyFence(device.handle, work.done, nullptr);
            vk.DestroySemaphore(device.handle, work.acquired, nullptr);
        }
        vk.DestroyCommandPool(device.handle, pool, nullptr);
        vk.DestroyBuffer(device.handle, sign, nullptr);
        vk.FreeMemory(device.handle, sign_memory, nullptr);
        for (Frame& frame : frames) {
            generator->RemovePicture(frame.picture);
            vk.DestroySemaphore(device.handle, frame.drawn, nullptr);
            vk.DestroyImage(device.handle, frame.image, nullptr);
            vk.FreeMemory(device.handle, frame.memory, nullptr);
        }
        generator.reset();
        for (const VkSemaphore semaphore : shown_ready) {
            vk.DestroySemaphore(device.handle, semaphore, nullptr);
        }
        vk.DestroySwapchainKHR(device.handle, swapchain, nullptr);
    }

    void Work() {
        try {
            while (Step()) {
            }
        } catch (const std::exception& error) {
            Log("Frame generation stopped: %s", error.what());
            device.is_usable = false; // The program's next swapchain works without it
            Outdated();
        }
        Report(true);
    }

    /// Does the one thing that comes next, or waits for it. Frames are shown at their time while the
    /// graphics card already works on the ones after them; otherwise the game could be no faster
    /// than all of it one after the other.
    bool Step() {
        std::optional<Arrival> next;
        {
            std::scoped_lock lk{mutex};
            if (is_stopping) {
                return false;
            }
            if (!arrived.empty()) {
                next = arrived.front();
            }
        }
        const auto now = Clock::now();
        if (!due.empty() && now >= due.front().at) {
            const VkImage image = due.front().image;
            due.pop_front();
            Show(image);
            Report(false);
            return true;
        }
        if (job && IsDone(*job->work)) {
            Completed();
            return true;
        }
        const bool can_start = !job && next && MayStart();
        const bool is_showing = IsShowing();
        if (can_start && !is_showing) {
            Start(*next);
            return true;
        }

        std::optional<Clock::time_point> until;
        if (!due.empty()) {
            until = due.front().at;
            if (*until - now < std::chrono::microseconds{500}) {
                sleeper.Until(*until);
                return true;
            }
            *until -= std::chrono::microseconds{300};
        }
        if (job && !until) {
            Finish(*job->work);
            return true;
        }
        if (job || can_start) {
            // Nothing tells that the graphics card has finished, so look again soon.
            const auto soon = now + std::chrono::microseconds{500};
            until = until ? std::min(*until, soon) : soon;
        }
        alarm.Wait(until);
        return true;
    }

    /// Only the newest frame of the game may still wait: there is room for one made frame, and the
    /// next work gives back the frame before. With one queue even that one could not be shown at its
    /// time while the next is made.
    [[nodiscard]] bool MayStart() const {
        return due.empty() || (device.show_queue != device.own_queue && due.size() == 1 &&
                               !due.front().is_made);
    }

    /// Whether the graphics card still copies a frame to the display's images.
    [[nodiscard]] bool IsShowing() const {
        return std::any_of(works.begin(), works.end(), [this](const Work_& work) {
            return work.is_showing && !IsDone(work);
        });
    }

    void Start(const Arrival& arrival) {
        Frame& now = frames[arrival.index];
        const bool is_on = extra_frames.IsOn();
        const bool can_make = pace.Arrived(arrival.at) && last.has_value() && is_on && is_prepared;
        Work_& work = Begin();
        const auto started = Clock::now();
        Move(work.commands, now.image, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR, VK_IMAGE_LAYOUT_GENERAL);
        if (is_on) {
            generator->Prepare(work.commands, now.picture);
        }
        is_prepared = is_on;
        if (can_make) {
            generator->Between(work.commands, frames[*last].picture, now.picture);
        }
        if (before_last) {
            // Nothing uses it any more: it was shown, and the work on the frame after it is done.
            Move(work.commands, frames[*before_last].image, VK_IMAGE_LAYOUT_GENERAL,
                 VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        }
        Submit(device.own_queue, work, now.drawn, {});
        job = Job{arrival, &work, can_make, started};
        {
            std::scoped_lock lk{mutex};
            arrived.pop_front();
        }
        changed.notify_all();
    }

    void Completed() {
        Finish(*job->work);
        const auto now = Clock::now();
        if (before_last) {
            {
                std::scoped_lock lk{mutex};
                free.push_back(*before_last);
            }
            changed.notify_all();
        }
        before_last = last;
        last = job->arrival.index;
        ++stats.frames;
        auto at = now;
        if (!due.empty()) {
            at = std::max(at, due.back().at + pace.Half() / 2);
        }
        if (job->can_make) {
            stats.milliseconds += Milliseconds{now - job->started}.count();
            // Shown a steady time after the game's frame came, so that both keep the game's rhythm.
            const Milliseconds took = now - job->arrival.at;
            usual_delay = usual_delay == Milliseconds{} ? took : usual_delay + (took - usual_delay) * 0.1;
            at = std::max(at, job->arrival.at +
                                  std::chrono::duration_cast<Clock::duration>(usual_delay * 1.1));
            if (scenes.IsCut(generator->LastReport().Share())) {
                ++stats.new_scenes;
            } else {
                ++stats.made;
                due.push_back({generator->Result(), true, at});
            }
            // Also after a cut, or this frame would come early and the next one seem late.
            at += pace.Half();
        }
        due.push_back({frames[*last].image, false, at});
        job.reset();
    }

    [[nodiscard]] bool IsDone(const Work_& work) const {
        if (!work.is_running) {
            return true;
        }
        const VkResult result = vk.WaitForFences(device.handle, 1, &work.done, VK_TRUE, 0);
        if (result != VK_TIMEOUT) {
            Require(result, "vkWaitForFences");
        }
        return result == VK_SUCCESS;
    }

    Work_& Begin() {
        Work_& work = works[next_work];
        next_work = (next_work + 1) % works.size();
        Finish(work);
        const VkCommandBufferBeginInfo info{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, nullptr,
                                            VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, nullptr};
        Require(vk.BeginCommandBuffer(work.commands, &info), "vkBeginCommandBuffer");
        return work;
    }

    void Submit(VkQueue queue, Work_& work, VkSemaphore wait, VkSemaphore signal) {
        Require(vk.EndCommandBuffer(work.commands), "vkEndCommandBuffer");
        const VkPipelineStageFlags stage = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        const VkSubmitInfo info{.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
                                .pNext = nullptr,
                                .waitSemaphoreCount = 1,
                                .pWaitSemaphores = &wait,
                                .pWaitDstStageMask = &stage,
                                .commandBufferCount = 1,
                                .pCommandBuffers = &work.commands,
                                .signalSemaphoreCount = signal ? 1u : 0u,
                                .pSignalSemaphores = &signal};
        Require(device.Submit(queue, info, work.done), "vkQueueSubmit");
        work.is_running = true;
        work.is_showing = signal != VkSemaphore{};
    }

    void Finish(Work_& work) {
        if (work.is_running) {
            Require(vk.WaitForFences(device.handle, 1, &work.done, VK_TRUE, UINT64_MAX),
                    "vkWaitForFences");
            Require(vk.ResetFences(device.handle, 1, &work.done), "vkResetFences");
            work.is_running = false;
        }
    }

    void Move(VkCommandBuffer commands, VkImage image, VkImageLayout from, VkImageLayout to) const {
        const VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                                           nullptr,
                                           VK_ACCESS_MEMORY_WRITE_BIT,
                                           VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT,
                                           from,
                                           to,
                                           VK_QUEUE_FAMILY_IGNORED,
                                           VK_QUEUE_FAMILY_IGNORED,
                                           image,
                                           {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
        vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                              VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, nullptr, 0, nullptr, 1,
                              &barrier);
    }

    void Show(VkImage image) {
        if (is_hidden) {
            return;
        }
        Work_& work = Begin();
        std::uint32_t index = 0;
        VkResult acquired = VK_TIMEOUT;
        while (acquired == VK_TIMEOUT || acquired == VK_NOT_READY) {
            // A display that takes no frames must not keep the program from closing.
            acquired = vk.AcquireNextImageKHR(device.handle, swapchain, 200'000'000, work.acquired,
                                              {}, &index);
            std::scoped_lock lk{mutex};
            if (is_stopping && acquired != VK_SUCCESS && acquired != VK_SUBOPTIMAL_KHR) {
                acquired = VK_ERROR_OUT_OF_DATE_KHR;
            }
        }
        if (acquired != VK_SUCCESS && acquired != VK_SUBOPTIMAL_KHR) {
            Require(vk.EndCommandBuffer(work.commands), "vkEndCommandBuffer");
            Refused(acquired, "vkAcquireNextImageKHR");
            return;
        }
        Move(work.commands, shown[index], VK_IMAGE_LAYOUT_UNDEFINED,
             VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        const VkOffset3D end{static_cast<std::int32_t>(extent.width),
                             static_cast<std::int32_t>(extent.height), 1};
        const VkImageBlit whole{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                {{}, end},
                                {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                {{}, end}};
        vk.CmdBlitImage(work.commands, image, VK_IMAGE_LAYOUT_GENERAL, shown[index],
                        VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &whole, VK_FILTER_NEAREST);
        if (sign) {
            DrawSign(work, shown[index]);
        }
        Move(work.commands, shown[index], VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
             VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
        Submit(device.show_queue, work, work.acquired, shown_ready[index]);
        const VkPresentInfoKHR info{.sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
                                    .pNext = nullptr,
                                    .waitSemaphoreCount = 1,
                                    .pWaitSemaphores = &shown_ready[index],
                                    .swapchainCount = 1,
                                    .pSwapchains = &swapchain,
                                    .pImageIndices = &index,
                                    .pResults = nullptr};
        VkResult result;
        {
            std::scoped_lock lk{device.Queue(device.show_queue).mutex};
            result = vk.QueuePresentKHR(device.show_queue, &info);
        }
        ++stats.shown;
        if (result != VK_SUCCESS) {
            Refused(result, "vkQueuePresentKHR");
        } else if (acquired == VK_SUBOPTIMAL_KHR) {
            Outdated();
        }
    }

    /// The window changed: the program has to make a new swapchain. Anything else is an error.
    void Refused(VkResult result, const char* what) {
        if (result != VK_SUBOPTIMAL_KHR && result != VK_ERROR_OUT_OF_DATE_KHR &&
            result != VK_ERROR_SURFACE_LOST_KHR) {
            Require(result, what);
        }
        is_hidden = result != VK_SUBOPTIMAL_KHR;
        Outdated();
    }

    void Outdated() {
        {
            std::scoped_lock lk{mutex};
            is_outdated = true;
        }
        changed.notify_all();
    }

    void Report(bool is_last) {
        const auto now = Clock::now();
        const double seconds = Milliseconds{now - stats.since}.count() / 1000.0;
        if (seconds < 10.0 && !(is_last && stats.frames > 0)) {
            return;
        }
        Log("%.1f frames a second from the game, %.1f shown, %u made, %.2f ms each, %u new scenes, "
            "in %.1f s, %.0f%% unexplained",
            stats.frames / seconds, stats.shown / seconds, stats.made,
            stats.milliseconds / std::max(stats.made + stats.new_scenes, 1u), stats.new_scenes,
            seconds, scenes.Usual() * 100.0);
        stats = {.since = now};
    }

    DeviceData& device;
    const Calls& vk;
    VkExtent2D extent;
    VkSwapchainKHR swapchain{};
    std::vector<VkImage> shown;
    std::vector<VkSemaphore> shown_ready;
    std::optional<Generator> generator;
    std::vector<Frame> frames;
    VkCommandPool pool{};
    std::array<Work_, 12> works{};
    std::size_t next_work{};

    // Only the worker uses these.
    Pace pace;
    SceneWatch scenes;
    Switch extra_frames;
    bool is_prepared{}; ///< Whether the last frame can be used to make one
    VkBuffer sign{};
    VkDeviceMemory sign_memory{};
    char* sign_pixels{};
    std::vector<std::uint32_t> sign_picture;
    std::uint32_t counted{};
    Clock::time_point counted_since = Clock::now();
    Sleeper sleeper;
    std::optional<std::uint32_t> last;        ///< The newest frame whose work is done
    std::optional<std::uint32_t> before_last; ///< Goes back to the program with the next work
    std::optional<Job> job;
    std::deque<Due> due;
    Milliseconds usual_delay{}; ///< From a frame of the game to the made one before it
    bool is_hidden{};
    struct {
        std::uint32_t frames{}, shown{}, made{}, new_scenes{};
        double milliseconds{};
        Clock::time_point since = Clock::now();
    } stats;

    std::mutex mutex;
    std::condition_variable changed;
    Alarm alarm; ///< For the worker
    std::deque<std::uint32_t> free;  ///< Frames the program may draw into
    std::deque<Arrival> arrived;     ///< Frames the program has finished
    bool is_stopping{};
    bool is_outdated{};
    std::thread worker;
};

static std::shared_mutex registry_mutex;
static std::map<void*, std::shared_ptr<InstanceData>> instances;
static std::map<void*, std::shared_ptr<DeviceData>> devices;

/// All objects of one instance or device start with the same pointer.
static void* Key(const void* handle) {
    return *static_cast<void* const*>(handle);
}

static std::shared_ptr<InstanceData> FindInstance(const void* handle) {
    std::shared_lock lk{registry_mutex};
    const auto it = instances.find(Key(handle));
    return it == instances.end() ? nullptr : it->second;
}

static std::shared_ptr<DeviceData> FindDevice(const void* handle) {
    std::shared_lock lk{registry_mutex};
    const auto it = devices.find(Key(handle));
    return it == devices.end() ? nullptr : it->second;
}

template <class Info>
static Info* FindLink(const void* next, VkStructureType type, VkLayerFunction function) {
    auto* info = static_cast<Info*>(const_cast<void*>(next));
    while (info && !(info->sType == type && info->function == function)) {
        info = static_cast<Info*>(const_cast<void*>(info->pNext));
    }
    return info;
}

static VKAPI_ATTR VkResult VKAPI_CALL CreateInstance(const VkInstanceCreateInfo* info,
                                                     const VkAllocationCallbacks* allocator,
                                                     VkInstance* instance) {
    auto* link = FindLink<VkLayerInstanceCreateInfo>(
        info->pNext, VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO, VK_LAYER_LINK_INFO);
    if (!link || !link->u.pLayerInfo) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    const auto get = link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;
    const auto create = reinterpret_cast<PFN_vkCreateInstance>(get({}, "vkCreateInstance"));
    const VkResult result = create(info, allocator, instance);
    if (result != VK_SUCCESS) {
        return result;
    }
    auto data = std::make_shared<InstanceData>();
    data->handle = *instance;
    data->get = get;
    const auto load = [&]<class Function>(Function& function, const char* name) {
        function = reinterpret_cast<Function>(get(*instance, name));
    };
    load(data->destroy, "vkDestroyInstance");
    load(data->memory, "vkGetPhysicalDeviceMemoryProperties");
    load(data->families, "vkGetPhysicalDeviceQueueFamilyProperties");
    load(data->formats, "vkGetPhysicalDeviceFormatProperties");
    load(data->capabilities, "vkGetPhysicalDeviceSurfaceCapabilitiesKHR");
    load(data->present_modes, "vkGetPhysicalDeviceSurfacePresentModesKHR");
    std::scoped_lock lk{registry_mutex};
    instances[Key(*instance)] = std::move(data);
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL DestroyInstance(VkInstance instance,
                                                  const VkAllocationCallbacks* allocator) {
    if (!instance) {
        return;
    }
    const auto data = FindInstance(instance);
    {
        std::scoped_lock lk{registry_mutex};
        instances.erase(Key(instance));
    }
    data->destroy(instance, allocator);
}

static VKAPI_ATTR VkResult VKAPI_CALL CreateDevice(VkPhysicalDevice physical,
                                                   const VkDeviceCreateInfo* wanted,
                                                   const VkAllocationCallbacks* allocator,
                                                   VkDevice* device) {
    const auto instance = FindInstance(physical);
    auto* link = FindLink<VkLayerDeviceCreateInfo>(
        wanted->pNext, VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO, VK_LAYER_LINK_INFO);
    if (!instance || !link || !link->u.pLayerInfo) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    const auto get_instance = link->u.pLayerInfo->pfnNextGetInstanceProcAddr;
    const auto get = link->u.pLayerInfo->pfnNextGetDeviceProcAddr;
    link->u.pLayerInfo = link->u.pLayerInfo->pNext;
    const auto* loader = FindLink<VkLayerDeviceCreateInfo>(
        wanted->pNext, VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO, VK_LOADER_DATA_CALLBACK);
    const auto create =
        reinterpret_cast<PFN_vkCreateDevice>(get_instance(instance->handle, "vkCreateDevice"));

    auto data = std::make_shared<DeviceData>();
    data->physical = physical;
    data->instance = instance;
    data->get = get;
    data->set_loader_data = loader ? loader->u.pfnSetDeviceLoaderData : nullptr;

    // Ask for two more queues where the program draws, so that a frame can be made while the
    // program's own work goes on, and another shown at its time while that one is made.
    std::uint32_t family_count = 0;
    instance->families(physical, &family_count, nullptr);
    std::vector<VkQueueFamilyProperties> families(family_count);
    instance->families(physical, &family_count, families.data());
    VkDeviceCreateInfo info = *wanted;
    std::vector<VkDeviceQueueCreateInfo> queues(
        wanted->pQueueCreateInfos, wanted->pQueueCreateInfos + wanted->queueCreateInfoCount);
    std::vector<float> priorities;
    constexpr VkQueueFlags needed = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
    for (auto& queue : queues) {
        const auto& family = families[queue.queueFamilyIndex];
        if (queue.flags != 0 || (family.queueFlags & needed) != needed) {
            continue;
        }
        data->family = queue.queueFamilyIndex;
        data->is_usable = data->set_loader_data != nullptr;
        if (queue.queueCount < family.queueCount) {
            data->own_index = queue.queueCount;
            data->own_count = std::min(family.queueCount - queue.queueCount, 2u);
            priorities.assign(queue.pQueuePriorities, queue.pQueuePriorities + queue.queueCount);
            priorities.resize(priorities.size() + data->own_count, 1.0f);
            queue.queueCount += data->own_count;
            queue.pQueuePriorities = priorities.data();
        }
        break;
    }
    info.pQueueCreateInfos = queues.data();
    VkResult result = create(physical, &info, allocator, device);
    if (result != VK_SUCCESS) {
        return result;
    }

    data->handle = *device;
    data->vk.Load(get, *device);
    const auto load = [&]<class Function>(Function& function, const char* name) {
        function = reinterpret_cast<Function>(get(*device, name));
    };
    load(data->get_queue2, "vkGetDeviceQueue2");
    load(data->bind_sparse, "vkQueueBindSparse");
    load(data->acquire2, "vkAcquireNextImage2KHR");
    load(data->submit2, "vkQueueSubmit2");
    if (!data->submit2) {
        load(data->submit2, "vkQueueSubmit2KHR");
    }
    instance->memory(physical, &data->memory);
    if (!data->vk.CreateSwapchainKHR) {
        data->is_usable = false;
    }
    for (std::uint32_t i = 0; i < data->own_count; ++i) {
        VkQueue& queue = i == 0 ? data->own_queue : data->show_queue;
        data->vk.GetDeviceQueue(*device, data->family, data->own_index + i, &queue);
        if (!data->set_loader_data || data->set_loader_data(*device, queue) != VK_SUCCESS) {
            data->is_usable = false;
        }
        data->Queue(queue).family = data->family;
    }
    if (!data->show_queue) {
        data->show_queue = data->own_queue;
    }
    std::scoped_lock lk{registry_mutex};
    devices[Key(*device)] = std::move(data);
    return VK_SUCCESS;
}

static VKAPI_ATTR void VKAPI_CALL DestroyDevice(VkDevice device,
                                                const VkAllocationCallbacks* allocator) {
    if (!device) {
        return;
    }
    const auto data = FindDevice(device);
    data->screens.clear();
    {
        std::scoped_lock lk{registry_mutex};
        devices.erase(Key(device));
    }
    data->vk.DestroyDevice(device, allocator);
}

static void Remember(DeviceData& data, std::uint32_t family, VkQueue queue) {
    if (!queue) {
        return;
    }
    data.Queue(queue).family = family;
    if (family == data.family) {
        VkQueue none{};
        data.program_queue.compare_exchange_strong(none, queue);
        if (!data.own_queue) {
            data.own_queue = data.show_queue = queue;
        }
    }
}

static VKAPI_ATTR void VKAPI_CALL GetDeviceQueue(VkDevice device, std::uint32_t family,
                                                 std::uint32_t index, VkQueue* queue) {
    const auto data = FindDevice(device);
    data->vk.GetDeviceQueue(device, family, index, queue);
    Remember(*data, family, *queue);
}

static VKAPI_ATTR void VKAPI_CALL GetDeviceQueue2(VkDevice device, const VkDeviceQueueInfo2* info,
                                                  VkQueue* queue) {
    const auto data = FindDevice(device);
    data->get_queue2(device, info, queue);
    Remember(*data, info->queueFamilyIndex, *queue);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueueSubmit(VkQueue queue, std::uint32_t count,
                                                  const VkSubmitInfo* infos, VkFence fence) {
    const auto data = FindDevice(queue);
    std::scoped_lock lk{data->Queue(queue).mutex};
    return data->vk.QueueSubmit(queue, count, infos, fence);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueueSubmit2(VkQueue queue, std::uint32_t count,
                                                   const VkSubmitInfo2* infos, VkFence fence) {
    const auto data = FindDevice(queue);
    std::scoped_lock lk{data->Queue(queue).mutex};
    return data->submit2(queue, count, infos, fence);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueueBindSparse(VkQueue queue, std::uint32_t count,
                                                      const VkBindSparseInfo* infos,
                                                      VkFence fence) {
    const auto data = FindDevice(queue);
    std::scoped_lock lk{data->Queue(queue).mutex};
    return data->bind_sparse(queue, count, infos, fence);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueueWaitIdle(VkQueue queue) {
    const auto data = FindDevice(queue);
    std::scoped_lock lk{data->Queue(queue).mutex};
    return data->vk.QueueWaitIdle(queue);
}

static VKAPI_ATTR VkResult VKAPI_CALL DeviceWaitIdle(VkDevice device) {
    const auto data = FindDevice(device);
    std::vector<std::unique_lock<std::mutex>> locks;
    std::scoped_lock lk{data->queues_mutex};
    for (const auto& [_, queue] : data->queues) {
        locks.emplace_back(queue->mutex);
    }
    return data->vk.DeviceWaitIdle(device);
}

static VKAPI_ATTR VkResult VKAPI_CALL CreateSwapchainKHR(VkDevice device,
                                                         const VkSwapchainCreateInfoKHR* wanted,
                                                         const VkAllocationCallbacks* allocator,
                                                         VkSwapchainKHR* swapchain) {
    const auto data = FindDevice(device);
    if (const auto old = data->Find(wanted->oldSwapchain)) {
        old->Stop();
    }
    if (data->is_usable && data->own_queue && data->program_queue && wanted->imageArrayLayers == 1 &&
        Generator::IsSupported(wanted->imageFormat, wanted->imageExtent)) {
        try {
            auto screen = std::make_shared<Screen>(*data, *wanted);
            *swapchain = screen->Handle();
            std::scoped_lock lk{data->screens_mutex};
            data->screens[*swapchain] = std::move(screen);
            return VK_SUCCESS;
        } catch (const std::exception& error) {
            Log("Frame generation is off for this window: %s", error.what());
        }
    } else {
        Log("Frame generation is off: %ux%u, format %d, %u layers, usable %d",
            wanted->imageExtent.width, wanted->imageExtent.height, wanted->imageFormat,
            wanted->imageArrayLayers, data->is_usable.load());
    }
    const VkResult result = data->vk.CreateSwapchainKHR(device, wanted, allocator, swapchain);
    if (result == VK_SUCCESS || !wanted->oldSwapchain) {
        return result;
    }
    // The attempt above may have retired the old one already.
    VkSwapchainCreateInfoKHR fresh = *wanted;
    fresh.oldSwapchain = {};
    return data->vk.CreateSwapchainKHR(device, &fresh, allocator, swapchain);
}

static VKAPI_ATTR void VKAPI_CALL DestroySwapchainKHR(VkDevice device, VkSwapchainKHR swapchain,
                                                      const VkAllocationCallbacks* allocator) {
    const auto data = FindDevice(device);
    std::shared_ptr<Screen> screen;
    {
        std::scoped_lock lk{data->screens_mutex};
        if (const auto it = data->screens.find(swapchain); it != data->screens.end()) {
            screen = std::move(it->second);
            data->screens.erase(it);
        }
    }
    if (!screen) {
        data->vk.DestroySwapchainKHR(device, swapchain, allocator);
    }
}

static VKAPI_ATTR VkResult VKAPI_CALL GetSwapchainImagesKHR(VkDevice device,
                                                            VkSwapchainKHR swapchain,
                                                            std::uint32_t* count, VkImage* images) {
    const auto data = FindDevice(device);
    if (const auto screen = data->Find(swapchain)) {
        return screen->Images(count, images);
    }
    return data->vk.GetSwapchainImagesKHR(device, swapchain, count, images);
}

static VKAPI_ATTR VkResult VKAPI_CALL AcquireNextImageKHR(VkDevice device, VkSwapchainKHR swapchain,
                                                          std::uint64_t timeout,
                                                          VkSemaphore semaphore, VkFence fence,
                                                          std::uint32_t* index) {
    const auto data = FindDevice(device);
    if (const auto screen = data->Find(swapchain)) {
        return screen->Acquire(timeout, semaphore, fence, index);
    }
    return data->vk.AcquireNextImageKHR(device, swapchain, timeout, semaphore, fence, index);
}

static VKAPI_ATTR VkResult VKAPI_CALL AcquireNextImage2KHR(VkDevice device,
                                                           const VkAcquireNextImageInfoKHR* info,
                                                           std::uint32_t* index) {
    const auto data = FindDevice(device);
    if (const auto screen = data->Find(info->swapchain)) {
        return screen->Acquire(info->timeout, info->semaphore, info->fence, index);
    }
    return data->acquire2(device, info, index);
}

static VKAPI_ATTR VkResult VKAPI_CALL QueuePresentKHR(VkQueue queue, const VkPresentInfoKHR* info) {
    const auto data = FindDevice(queue);
    std::vector<std::shared_ptr<Screen>> screens(info->swapchainCount);
    bool is_ours = false;
    for (std::uint32_t i = 0; i < info->swapchainCount; ++i) {
        screens[i] = data->Find(info->pSwapchains[i]);
        is_ours |= screens[i] != nullptr;
    }
    if (!is_ours) {
        std::scoped_lock lk{data->Queue(queue).mutex};
        return data->vk.QueuePresentKHR(queue, info);
    }
    const VkSwapchainPresentFenceInfoEXT* fences = nullptr;
    for (auto* next = static_cast<const VkBaseInStructure*>(info->pNext); next; next = next->pNext) {
        if (next->sType == VK_STRUCTURE_TYPE_SWAPCHAIN_PRESENT_FENCE_INFO_EXT) {
            fences = reinterpret_cast<const VkSwapchainPresentFenceInfoEXT*>(next);
        }
    }
    // The first one consumes what the program waits for.
    std::uint32_t wait_count = info->waitSemaphoreCount;
    VkResult worst = VK_SUCCESS;
    for (std::uint32_t i = 0; i < info->swapchainCount; ++i) {
        VkResult result;
        if (screens[i]) {
            result = screens[i]->Present(queue, info->pImageIndices[i], wait_count,
                                         info->pWaitSemaphores,
                                         fences ? fences->pFences[i] : VkFence{});
        } else {
            VkPresentInfoKHR one = *info;
            one.pNext = nullptr;
            one.waitSemaphoreCount = wait_count;
            one.swapchainCount = 1;
            one.pSwapchains = &info->pSwapchains[i];
            one.pImageIndices = &info->pImageIndices[i];
            one.pResults = nullptr;
            std::scoped_lock lk{data->Queue(queue).mutex};
            result = data->vk.QueuePresentKHR(queue, &one);
        }
        wait_count = 0;
        if (info->pResults) {
            info->pResults[i] = result;
        }
        if (result != VK_SUCCESS && (worst == VK_SUCCESS || result < 0)) {
            worst = result;
        }
    }
    return worst;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetDeviceProcAddr(VkDevice device,
                                                                  const char* name);
static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetInstanceProcAddr(VkInstance instance,
                                                                    const char* name);

struct Hook {
    std::string_view name;
    PFN_vkVoidFunction function;
};

#define HOOK(name) Hook{"vk" #name, reinterpret_cast<PFN_vkVoidFunction>(name)}
static const Hook device_hooks[] = {
    HOOK(GetDeviceProcAddr),
    HOOK(DestroyDevice),
    HOOK(GetDeviceQueue),
    HOOK(GetDeviceQueue2),
    HOOK(QueueSubmit),
    HOOK(QueueSubmit2),
    {"vkQueueSubmit2KHR", reinterpret_cast<PFN_vkVoidFunction>(QueueSubmit2)},
    HOOK(QueueBindSparse),
    HOOK(QueueWaitIdle),
    HOOK(DeviceWaitIdle),
    HOOK(CreateSwapchainKHR),
    HOOK(DestroySwapchainKHR),
    HOOK(GetSwapchainImagesKHR),
    HOOK(AcquireNextImageKHR),
    HOOK(AcquireNextImage2KHR),
    HOOK(QueuePresentKHR),
};
static const Hook instance_hooks[] = {
    HOOK(GetInstanceProcAddr),
    HOOK(CreateInstance),
    HOOK(DestroyInstance),
    HOOK(CreateDevice),
};
#undef HOOK

static PFN_vkVoidFunction FindHook(std::string_view name, bool with_instance) {
    for (const Hook& hook : device_hooks) {
        if (hook.name == name) {
            return hook.function;
        }
    }
    if (with_instance) {
        for (const Hook& hook : instance_hooks) {
            if (hook.name == name) {
                return hook.function;
            }
        }
    }
    return nullptr;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetDeviceProcAddr(VkDevice device,
                                                                  const char* name) {
    // A function the device does not have must stay missing.
    const auto next = FindDevice(device)->get(device, name);
    const auto hook = FindHook(name, false);
    return next && hook ? hook : next;
}

static VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL GetInstanceProcAddr(VkInstance instance,
                                                                    const char* name) {
    if (const auto hook = FindHook(name, true)) {
        return hook;
    }
    return instance ? FindInstance(instance)->get(instance, name) : nullptr;
}

} // namespace framegen

FRAMEGEN_EXPORT VKAPI_ATTR VkResult VKAPI_CALL
vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface* version) {
    if (version->loaderLayerInterfaceVersion < 2) {
        return VK_ERROR_INITIALIZATION_FAILED;
    }
    version->loaderLayerInterfaceVersion = 2;
    version->pfnGetInstanceProcAddr = framegen::GetInstanceProcAddr;
    version->pfnGetDeviceProcAddr = framegen::GetDeviceProcAddr;
    version->pfnGetPhysicalDeviceProcAddr = nullptr;
    return VK_SUCCESS;
}
