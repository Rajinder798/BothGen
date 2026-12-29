// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

// Draws the frame between two raw RGBA pictures. Runs without a screen, also on a software driver.
// Usage: framegen-picture WIDTH HEIGHT OUTPUT FRAME FRAME [FRAME...]; writes one frame per pair.

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

#include "generator.h"
#include "pace.h"

extern "C" VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(VkInstance, const char*);

static void Require(VkResult result, const char* what) {
    if (result != VK_SUCCESS) {
        std::fprintf(stderr, "%s failed: %d\n", what, result);
        std::exit(1);
    }
}

int main(int argc, char** argv) {
    if (argc < 6) {
        return 2;
    }
    const VkExtent2D size{static_cast<std::uint32_t>(std::atoi(argv[1])),
                          static_cast<std::uint32_t>(std::atoi(argv[2]))};
    const std::size_t bytes = std::size_t{size.width} * size.height * 4;
    std::vector<std::vector<char>> frames;
    for (int i = 4; i < argc; ++i) {
        std::ifstream file{argv[i], std::ios::binary};
        frames.emplace_back(std::istreambuf_iterator<char>{file}, std::istreambuf_iterator<char>{});
        if (frames.back().size() != bytes) {
            return 2;
        }
    }

    const auto global = [](VkInstance instance, const char* name) {
        return vkGetInstanceProcAddr(instance, name);
    };
    const VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO, nullptr, "test", 0, nullptr, 0,
                                VK_API_VERSION_1_1};
    const VkInstanceCreateInfo instance_info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, nullptr, 0,
                                             &app, 0, nullptr, 0, nullptr};
    VkInstance instance{};
    Require(reinterpret_cast<PFN_vkCreateInstance>(global({}, "vkCreateInstance"))(
                &instance_info, nullptr, &instance),
            "vkCreateInstance");
#define LOAD(name) const auto name = reinterpret_cast<PFN_##name>(global(instance, #name))
    LOAD(vkEnumeratePhysicalDevices);
    LOAD(vkGetPhysicalDeviceMemoryProperties);
    LOAD(vkCreateDevice);
    LOAD(vkGetDeviceProcAddr);
    LOAD(vkDestroyInstance);
#undef LOAD
    std::uint32_t count = 1;
    VkPhysicalDevice physical{};
    const VkResult found = vkEnumeratePhysicalDevices(instance, &count, &physical);
    if (count == 0 || (found != VK_SUCCESS && found != VK_INCOMPLETE)) {
        return 77; // No driver: nothing to test
    }
    VkPhysicalDeviceMemoryProperties memory{};
    vkGetPhysicalDeviceMemoryProperties(physical, &memory);
    const float priority = 1.0f;
    const VkDeviceQueueCreateInfo queue_info{
        VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, nullptr, 0, 0, 1, &priority};
    const VkDeviceCreateInfo device_info{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, nullptr, 0, 1,
                                         &queue_info, 0, nullptr, 0, nullptr, nullptr};
    VkDevice device{};
    Require(vkCreateDevice(physical, &device_info, nullptr, &device), "vkCreateDevice");
    framegen::Calls vk;
    vk.Load(vkGetDeviceProcAddr, device);
    VkQueue queue{};
    vk.GetDeviceQueue(device, 0, 0, &queue);

    // One host visible buffer carries the pictures in and the results out.
    const VkBufferCreateInfo buffer_info{
        VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, nullptr, 0, bytes * 2,
        VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT,
        VK_SHARING_MODE_EXCLUSIVE, 0, nullptr};
    VkBuffer buffer{};
    Require(vk.CreateBuffer(device, &buffer_info, nullptr, &buffer), "vkCreateBuffer");
    const auto allocate = [&](const VkMemoryRequirements& needs, VkMemoryPropertyFlags wanted) {
        for (std::uint32_t i = 0; i < memory.memoryTypeCount; ++i) {
            if ((needs.memoryTypeBits >> i & 1) != 0 &&
                (memory.memoryTypes[i].propertyFlags & wanted) == wanted) {
                const VkMemoryAllocateInfo info{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, nullptr,
                                                needs.size, i};
                VkDeviceMemory result{};
                Require(vk.AllocateMemory(device, &info, nullptr, &result), "vkAllocateMemory");
                return result;
            }
        }
        std::exit(1);
    };
    VkMemoryRequirements needs{};
    vk.GetBufferMemoryRequirements(device, buffer, &needs);
    const VkDeviceMemory buffer_memory = allocate(
        needs, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    Require(vk.BindBufferMemory(device, buffer, buffer_memory, 0), "vkBindBufferMemory");
    char* mapped{};
    Require(vk.MapMemory(device, buffer_memory, 0, VK_WHOLE_SIZE, 0,
                         reinterpret_cast<void**>(&mapped)),
            "vkMapMemory");

    const auto make_image = [&](VkImageUsageFlags usage) {
        const VkImageCreateInfo info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
                                     nullptr,
                                     0,
                                     VK_IMAGE_TYPE_2D,
                                     VK_FORMAT_R8G8B8A8_UNORM,
                                     {size.width, size.height, 1},
                                     1,
                                     1,
                                     VK_SAMPLE_COUNT_1_BIT,
                                     VK_IMAGE_TILING_OPTIMAL,
                                     usage,
                                     VK_SHARING_MODE_EXCLUSIVE,
                                     0,
                                     nullptr,
                                     VK_IMAGE_LAYOUT_UNDEFINED};
        VkImage image{};
        Require(vk.CreateImage(device, &info, nullptr, &image), "vkCreateImage");
        vk.GetImageMemoryRequirements(device, image, &needs);
        const VkDeviceMemory image_memory = allocate(needs, 0);
        Require(vk.BindImageMemory(device, image, image_memory, 0), "vkBindImageMemory");
        return std::pair{image, image_memory};
    };
    const std::pair<VkImage, VkDeviceMemory> images[2] = {
        make_image(VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT),
        make_image(VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT)};
    const auto shown =
        make_image(VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT);

    const VkCommandPoolCreateInfo pool_info{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, nullptr,
                                            VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0};
    VkCommandPool pool{};
    Require(vk.CreateCommandPool(device, &pool_info, nullptr, &pool), "vkCreateCommandPool");
    const VkCommandBufferAllocateInfo command_info{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                                   nullptr, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY,
                                                   1};
    VkCommandBuffer commands{};
    Require(vk.AllocateCommandBuffers(device, &command_info, &commands),
            "vkAllocateCommandBuffers");
    const auto barrier = [&](VkImage image, VkImageLayout from, VkImageLayout to) {
        const VkImageMemoryBarrier info{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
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
                              &info);
    };

    std::ofstream output{argv[3], std::ios::binary};
    {
        framegen::Generator generator{vk, device, memory, size, 2};
        framegen::Generator::Picture pictures[2];
        framegen::SceneWatch watch;
        for (int i = 0; i < 2; ++i) {
            generator.AddPicture(pictures[i], images[i].first, VK_FORMAT_R8G8B8A8_UNORM);
        }
        for (std::size_t i = 0; i < frames.size(); ++i) {
            auto& now = pictures[i % 2];
            const VkImage image = images[i % 2].first;
            std::memcpy(mapped, frames[i].data(), bytes);
            const VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
                                                 nullptr,
                                                 VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
                                                 nullptr};
            Require(vk.BeginCommandBuffer(commands, &begin), "vkBeginCommandBuffer");
            barrier(image, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
            VkBufferImageCopy copy{
                0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {}, {size.width, size.height, 1}};
            vk.CmdCopyBufferToImage(commands, buffer, image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                                    1, &copy);
            barrier(image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_GENERAL);
            generator.Prepare(commands, now);
            if (i > 0) {
                generator.Between(commands, pictures[1 - i % 2], now);
                barrier(shown.first, VK_IMAGE_LAYOUT_UNDEFINED,
                        VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
                const VkOffset3D end{static_cast<std::int32_t>(size.width),
                                     static_cast<std::int32_t>(size.height), 1};
                const VkImageBlit blit{{VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                       {{}, end},
                                       {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1},
                                       {{}, end}};
                vk.CmdBlitImage(commands, generator.Result(), VK_IMAGE_LAYOUT_GENERAL, shown.first,
                                VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &blit, VK_FILTER_NEAREST);
                barrier(shown.first, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,
                        VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
                copy.bufferOffset = bytes;
                vk.CmdCopyImageToBuffer(commands, shown.first, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                                        buffer, 1, &copy);
                barrier(shown.first, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
                        VK_IMAGE_LAYOUT_GENERAL);
            }
            Require(vk.EndCommandBuffer(commands), "vkEndCommandBuffer");
            const VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO, nullptr, 0,      nullptr,
                                      nullptr,                       1,       &commands, 0,
                                      nullptr};
            const auto start = std::chrono::steady_clock::now();
            Require(vk.QueueSubmit(queue, 1, &submit, {}), "vkQueueSubmit");
            Require(vk.QueueWaitIdle(queue), "vkQueueWaitIdle");
            if (i > 0) {
                output.write(mapped + bytes, static_cast<std::streamsize>(bytes));
                const auto report = generator.LastReport();
                const std::chrono::duration<double, std::milli> took =
                    std::chrono::steady_clock::now() - start;
                std::printf("unexplained %.2f%% new scene %d, %.0f ms\n",
                            100.0 * report.unexplained / std::max(report.pixels, 1u), watch.IsCut(report.Share()),
                            took.count());
            }
        }
        for (auto& picture : pictures) {
            generator.RemovePicture(picture);
        }
    }
    for (const auto& [image, image_memory] : {images[0], images[1], shown}) {
        vk.DestroyImage(device, image, nullptr);
        vk.FreeMemory(device, image_memory, nullptr);
    }
    vk.DestroyCommandPool(device, pool, nullptr);
    vk.DestroyBuffer(device, buffer, nullptr);
    vk.FreeMemory(device, buffer_memory, nullptr);
    vk.DestroyDevice(device, nullptr);
    vkDestroyInstance(instance, nullptr);
    return 0;
}
