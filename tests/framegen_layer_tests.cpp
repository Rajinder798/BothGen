// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

// A small program that shows frames the way the engines do, on a display that exists only in
// memory (on Windows, in a small window). The loader puts the frame generation layer in between; the test then reads its log.

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#define VK_USE_PLATFORM_WIN32_KHR
#define NOMINMAX
#endif
#include <vulkan/vulkan.h>

static void Require(bool condition, const std::string& what) {
    if (!condition) {
        std::fprintf(stderr, "FAILED: %s\n", what.c_str());
        std::exit(1);
    }
}

static void Require(VkResult result, const char* what) {
    Require(result == VK_SUCCESS, std::string{what} + " returned " + std::to_string(result));
}

struct Program {
#ifdef _WIN32
    HWND window{};
#endif
    VkInstance instance{};
    VkSurfaceKHR surface{};
    VkPhysicalDevice physical{};
    VkDevice device{};
    VkQueue queue{};
    VkCommandPool pool{};
    VkSwapchainKHR swapchain{};
    std::vector<VkImage> images;
    std::vector<VkCommandBuffer> commands;
    std::vector<VkFence> done;
    std::vector<VkSemaphore> acquired, drawn;

    bool Start() {
        const char* extensions[] = {VK_KHR_SURFACE_EXTENSION_NAME,
#ifdef _WIN32
                                    VK_KHR_WIN32_SURFACE_EXTENSION_NAME
#else
                                    VK_EXT_HEADLESS_SURFACE_EXTENSION_NAME
#endif
        };
        const VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO, nullptr, "test", 0,
                                    nullptr, 0, VK_API_VERSION_1_1};
        const VkInstanceCreateInfo info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, nullptr, 0, &app,
                                        0, nullptr, 2, extensions};
        const VkResult result = vkCreateInstance(&info, nullptr, &instance);
        if (result == VK_ERROR_EXTENSION_NOT_PRESENT || result == VK_ERROR_INCOMPATIBLE_DRIVER) {
            return false;
        }
        Require(result, "vkCreateInstance");
        std::uint32_t count = 1;
        vkEnumeratePhysicalDevices(instance, &count, &physical);
        if (count == 0) {
            return false;
        }
#ifdef _WIN32
        window = CreateWindowExA(0, "STATIC", "Frame generation test", WS_POPUP | WS_VISIBLE, 0, 0,
                                 160, 96, nullptr, nullptr, GetModuleHandleA(nullptr), nullptr);
        const VkWin32SurfaceCreateInfoKHR surface_info{
            VK_STRUCTURE_TYPE_WIN32_SURFACE_CREATE_INFO_KHR, nullptr, 0, GetModuleHandleA(nullptr),
            window};
        Require(vkCreateWin32SurfaceKHR(instance, &surface_info, nullptr, &surface),
                "vkCreateWin32SurfaceKHR");
#else
        const auto create = reinterpret_cast<PFN_vkCreateHeadlessSurfaceEXT>(
            vkGetInstanceProcAddr(instance, "vkCreateHeadlessSurfaceEXT"));
        const VkHeadlessSurfaceCreateInfoEXT surface_info{
            VK_STRUCTURE_TYPE_HEADLESS_SURFACE_CREATE_INFO_EXT, nullptr, 0};
        Require(create(instance, &surface_info, nullptr, &surface), "vkCreateHeadlessSurfaceEXT");
#endif
        VkBool32 can_present = VK_FALSE;
        vkGetPhysicalDeviceSurfaceSupportKHR(physical, 0, surface, &can_present);
        Require(can_present == VK_TRUE, "the first queue family can present");
        const float priority = 1.0f;
        const VkDeviceQueueCreateInfo queue_info{
            VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, nullptr, 0, 0, 1, &priority};
        const char* swapchain_extension = VK_KHR_SWAPCHAIN_EXTENSION_NAME;
        const VkDeviceCreateInfo device_info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, nullptr, 0, 1,
                                             &queue_info, 0, nullptr, 1, &swapchain_extension,
                                             nullptr};
        Require(vkCreateDevice(physical, &device_info, nullptr, &device), "vkCreateDevice");
        vkGetDeviceQueue(device, 0, 0, &queue);
        const VkCommandPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, nullptr,
                                                VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0};
        Require(vkCreateCommandPool(device, &pool_info, nullptr, &pool), "vkCreateCommandPool");
        return true;
    }

    void MakeSwapchain(VkExtent2D size) {
#ifdef _WIN32
        SetWindowPos(window, nullptr, 0, 0, static_cast<int>(size.width),
                     static_cast<int>(size.height), SWP_NOMOVE | SWP_NOZORDER);
        for (MSG message; PeekMessageA(&message, nullptr, 0, 0, PM_REMOVE);) {
            DispatchMessageA(&message);
        }
#endif
        const VkSwapchainKHR old = swapchain;
        VkSurfaceCapabilitiesKHR limits{};
        vkGetPhysicalDeviceSurfaceCapabilitiesKHR(physical, surface, &limits);
        const VkSwapchainCreateInfoKHR info{
            .sType = VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR,
            .pNext = nullptr,
            .flags = 0,
            .surface = surface,
            .minImageCount = limits.minImageCount + 1,
            .imageFormat = VK_FORMAT_B8G8R8A8_UNORM,
            .imageColorSpace = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR,
            .imageExtent = size,
            .imageArrayLayers = 1,
            .imageUsage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT,
            .imageSharingMode = VK_SHARING_MODE_EXCLUSIVE,
            .queueFamilyIndexCount = 0,
            .pQueueFamilyIndices = nullptr,
            .preTransform = VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR,
            .compositeAlpha = VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR,
            .presentMode = VK_PRESENT_MODE_FIFO_KHR,
            .clipped = VK_TRUE,
            .oldSwapchain = old};
        Require(vkCreateSwapchainKHR(device, &info, nullptr, &swapchain), "vkCreateSwapchainKHR");
        DropSwapchain(old);
        std::uint32_t count = 0;
        Require(vkGetSwapchainImagesKHR(device, swapchain, &count, nullptr), "image count");
        images.resize(count);
        Require(vkGetSwapchainImagesKHR(device, swapchain, &count, images.data()), "images");
        commands.resize(count);
        const VkCommandBufferAllocateInfo command_info{
            VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, nullptr, pool,
            VK_COMMAND_BUFFER_LEVEL_PRIMARY, count};
        Require(vkAllocateCommandBuffers(device, &command_info, commands.data()), "commands");
        for (std::uint32_t i = 0; i < count; ++i) {
            const VkFenceCreateInfo fence{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, nullptr,
                                          VK_FENCE_CREATE_SIGNALED_BIT};
            const VkSemaphoreCreateInfo semaphore{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, nullptr,
                                                  0};
            Require(vkCreateFence(device, &fence, nullptr, &done.emplace_back()), "fence");
            Require(vkCreateSemaphore(device, &semaphore, nullptr, &acquired.emplace_back()), "");
            Require(vkCreateSemaphore(device, &semaphore, nullptr, &drawn.emplace_back()), "");
        }
    }

    void DropSwapchain(VkSwapchainKHR old) {
        if (!old) {
            return;
        }
        vkDeviceWaitIdle(device);
        vkDestroySwapchainKHR(device, old, nullptr);
        vkFreeCommandBuffers(device, pool, static_cast<std::uint32_t>(commands.size()),
                             commands.data());
        for (std::size_t i = 0; i < done.size(); ++i) {
            vkDestroyFence(device, done[i], nullptr);
            vkDestroySemaphore(device, acquired[i], nullptr);
            vkDestroySemaphore(device, drawn[i], nullptr);
        }
        done.clear();
        acquired.clear();
        drawn.clear();
    }

    /// Draws nothing but one color, brighter with every frame.
    void Show(int number) {
        const std::size_t slot = static_cast<std::size_t>(number) % done.size();
        vkWaitForFences(device, 1, &done[slot], VK_TRUE, UINT64_MAX);
        vkResetFences(device, 1, &done[slot]);
        std::uint32_t index = 0;
        Require(vkAcquireNextImageKHR(device, swapchain, UINT64_MAX, acquired[slot], {}, &index),
                "vkAcquireNextImageKHR");
        const VkCommandBuffer buffer = commands[slot];
        const VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, nullptr,
                                             VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, nullptr};
        vkBeginCommandBuffer(buffer, &begin);
        VkImageMemoryBarrier barrier{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
                                     nullptr,
                                     0,
                                     VK_ACCESS_TRANSFER_WRITE_BIT,
                                     VK_IMAGE_LAYOUT_UNDEFINED,
                                     VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                                     VK_QUEUE_FAMILY_IGNORED,
                                     VK_QUEUE_FAMILY_IGNORED,
                                     images[index],
                                     {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
        vkCmdPipelineBarrier(buffer, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             0, 0, nullptr, 0, nullptr, 1, &barrier);
        const float level = static_cast<float>(number % 100) / 100.0f;
        const VkClearColorValue color{{level, level, level, 1.0f}};
        vkCmdClearColorImage(buffer, images[index], barrier.newLayout, &color, 1,
                             &barrier.subresourceRange);
        barrier.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
        barrier.dstAccessMask = 0;
        barrier.oldLayout = barrier.newLayout;
        barrier.newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR;
        vkCmdPipelineBarrier(buffer, VK_PIPELINE_STAGE_TRANSFER_BIT,
                             VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0, 0, nullptr, 0, nullptr, 1,
                             &barrier);
        vkEndCommandBuffer(buffer);
        const VkPipelineStageFlags stage = VK_PIPELINE_STAGE_TRANSFER_BIT;
        const VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO, nullptr, 1, &acquired[slot],
                                  &stage, 1, &buffer, 1, &drawn[slot]};
        Require(vkQueueSubmit(queue, 1, &submit, done[slot]), "vkQueueSubmit");
        const VkPresentInfoKHR present{VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, nullptr, 1, &drawn[slot],
                                       1, &swapchain, &index, nullptr};
        Require(vkQueuePresentKHR(queue, &present), "vkQueuePresentKHR");
    }

    void Finish() {
        DropSwapchain(swapchain);
        vkDestroyCommandPool(device, pool, nullptr);
        vkDestroyDevice(device, nullptr);
        vkDestroySurfaceKHR(instance, surface, nullptr);
        vkDestroyInstance(instance, nullptr);
    }
};

static std::vector<std::string> ReadLog(const char* path) {
    std::ifstream file{path};
    std::vector<std::string> lines;
    for (std::string line; std::getline(file, line);) {
        lines.push_back(line);
    }
    return lines;
}

int main() {
    const char* log = std::getenv("PS4_RUNTIME_FRAMEGEN_LOG");
    const char* switch_path = std::getenv("PS4_RUNTIME_FRAMEGEN_SWITCH");
    Require(log && switch_path, "PS4_RUNTIME_FRAMEGEN_LOG and _SWITCH are set");
    std::ofstream{switch_path} << 1;
    Program program;
    if (!program.Start()) {
        std::puts("No Vulkan driver with an invisible display: skipped");
        return 77;
    }
    const auto play = [&](int count, int milliseconds) {
        auto next = std::chrono::steady_clock::now();
        for (int i = 0; i < count; ++i) {
            program.Show(i);
            next += std::chrono::milliseconds{milliseconds};
            std::this_thread::sleep_until(next);
        }
    };
    program.MakeSwapchain({160, 96}); // A software driver may first compile what it runs
    play(30, 40);
    program.MakeSwapchain({160, 96});
    play(30, 40);
    program.MakeSwapchain({97, 71}); // The window changed its size
    play(20, 40);
    program.MakeSwapchain({64, 64}); // A loading screen: no extra frames
    play(4, 200);
    program.MakeSwapchain({120, 90}); // Switched off and on again while it runs
    std::ofstream{switch_path} << 0;
    play(20, 40);
    std::ofstream{switch_path} << 1;
    play(20, 40);
    program.MakeSwapchain({40, 30}); // Too small: must work without the layer
    play(5, 20);
    program.Finish();

    const auto lines = ReadLog(log);
    const auto matches = [&](std::size_t line, unsigned at_least, unsigned at_most,
                             double more = 1.5) {
        Require(line < lines.size(), "log line " + std::to_string(line));
        double game = 0.0, shown = 0.0;
        unsigned made = 0;
        Require(std::sscanf(lines[line].c_str(),
                            "%lf frames a second from the game, %lf shown, %u made", &game, &shown,
                            &made) == 3,
                "log line: " + lines[line]);
        Require(made >= at_least && made <= at_most,
                "between " + std::to_string(at_least) + " and " + std::to_string(at_most) +
                    " frames made: " + lines[line]);
        Require(made == 0 || shown > game * more, "more frames shown: " + lines[line]);
    };
    Require(lines.size() == 11, "eleven log lines");
    matches(3, 24, 30);
    matches(5, 15, 20);
    matches(7, 0, 0);
    matches(9, 10, 20, 1.2); // Only the second half
    Require(lines[10].starts_with("Frame generation is off"), lines[10]);
    std::puts("Frame generation layer: all checks passed");
    return 0;
}
