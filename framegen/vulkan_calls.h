// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

// Every device function the add-on calls itself. The calls go to the next part of the chain, not
// back into this add-on.
#define FRAMEGEN_DEVICE_CALLS(X)                                                                   \
    X(AcquireNextImageKHR) X(AllocateCommandBuffers) X(AllocateDescriptorSets) X(AllocateMemory)   \
    X(BeginCommandBuffer) X(BindBufferMemory) X(BindImageMemory) X(CmdBindDescriptorSets)          \
    X(CmdBindPipeline) X(CmdBlitImage) X(CmdCopyBufferToImage) X(CmdCopyImageToBuffer)             \
    X(CmdDispatch) X(CmdFillBuffer) X(CmdPipelineBarrier) X(CmdPushConstants) X(CreateBuffer)      \
    X(CreateCommandPool) X(CreateComputePipelines) X(CreateDescriptorPool)                         \
    X(CreateDescriptorSetLayout) X(CreateFence) X(CreateImage) X(CreateImageView)                  \
    X(CreatePipelineLayout) X(CreateSampler) X(CreateSemaphore) X(CreateShaderModule)              \
    X(CreateSwapchainKHR) X(DestroyBuffer) X(DestroyCommandPool) X(DestroyDescriptorPool)          \
    X(DestroyDescriptorSetLayout) X(DestroyDevice) X(DestroyFence) X(DestroyImage)                 \
    X(DestroyImageView) X(DestroyPipeline) X(DestroyPipelineLayout) X(DestroySampler)              \
    X(DestroySemaphore) X(DestroyShaderModule) X(DestroySwapchainKHR) X(DeviceWaitIdle)            \
    X(EndCommandBuffer) X(FreeMemory) X(GetBufferMemoryRequirements) X(GetDeviceQueue)             \
    X(GetImageMemoryRequirements) X(GetSwapchainImagesKHR) X(MapMemory) X(QueuePresentKHR)         \
    X(QueueSubmit) X(QueueWaitIdle) X(ResetFences) X(UpdateDescriptorSets) X(WaitForFences)

namespace framegen {

struct Calls {
#define X(name) PFN_vk##name name{};
    FRAMEGEN_DEVICE_CALLS(X)
#undef X

    /// Swapchain functions are missing on a device without a screen, which is fine for tests.
    void Load(PFN_vkGetDeviceProcAddr get, VkDevice device) {
#define X(name) name = reinterpret_cast<PFN_vk##name>(get(device, "vk" #name));
        FRAMEGEN_DEVICE_CALLS(X)
#undef X
    }
};

} // namespace framegen
