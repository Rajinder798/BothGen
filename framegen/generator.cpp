// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#include "generator.h"

#include <algorithm>
#include <span>
#include <stdexcept>
#include <string>

#include "shaders.h"

namespace framegen {

static constexpr VkFormat BrightnessFormat = VK_FORMAT_R32_SFLOAT;
static constexpr VkFormat MotionFormat = VK_FORMAT_R16G16B16A16_SFLOAT;
static constexpr std::uint32_t BlockSize = 4;
static constexpr std::uint32_t GroupSize = 8;

static VkExtent2D DivideUp(VkExtent2D size, std::uint32_t by) {
    return {(size.width + by - 1) / by, (size.height + by - 1) / by};
}

bool Generator::IsSupported(VkFormat format, VkExtent2D extent) {
    if (std::min(extent.width, extent.height) < 2u << Levels) {
        return false; // The coarsest level would be empty
    }
    switch (format) {
    case VK_FORMAT_B8G8R8A8_UNORM:
    case VK_FORMAT_R8G8B8A8_UNORM:
    case VK_FORMAT_A2B10G10R10_UNORM_PACK32:
    case VK_FORMAT_A2R10G10B10_UNORM_PACK32:
        return true;
    default:
        return false;
    }
}

void Generator::Require(VkResult value, const char* what) const {
    if (value != VK_SUCCESS) {
        throw std::runtime_error(std::string{what} + " failed: " + std::to_string(value));
    }
}

VkDeviceMemory Generator::Allocate(const VkMemoryRequirements& needs,
                                   VkMemoryPropertyFlags wanted) const {
    for (std::uint32_t i = 0; i < memory_types.memoryTypeCount; ++i) {
        if ((needs.memoryTypeBits >> i & 1) != 0 &&
            (memory_types.memoryTypes[i].propertyFlags & wanted) == wanted) {
            const VkMemoryAllocateInfo info{.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,
                                            .pNext = nullptr,
                                            .allocationSize = needs.size,
                                            .memoryTypeIndex = i};
            VkDeviceMemory memory{};
            Require(vk.AllocateMemory(device, &info, nullptr, &memory), "vkAllocateMemory");
            return memory;
        }
    }
    throw std::runtime_error("no suitable memory");
}

VkImageView Generator::View(VkImage image, VkFormat format, std::uint32_t level) const {
    const VkImageViewCreateInfo info{
        .sType = VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO,
        .pNext = nullptr,
        .flags = 0,
        .image = image,
        .viewType = VK_IMAGE_VIEW_TYPE_2D,
        .format = format,
        .components = {},
        .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, level, 1, 0, 1},
    };
    VkImageView view{};
    Require(vk.CreateImageView(device, &info, nullptr, &view), "vkCreateImageView");
    return view;
}

static VkImageCreateInfo ImageInfo(VkFormat format, VkExtent2D size, std::uint32_t levels,
                                   VkImageUsageFlags usage) {
    return {
        .sType = VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,
        .pNext = nullptr,
        .flags = 0,
        .imageType = VK_IMAGE_TYPE_2D,
        .format = format,
        .extent = {size.width, size.height, 1},
        .mipLevels = levels,
        .arrayLayers = 1,
        .samples = VK_SAMPLE_COUNT_1_BIT,
        .tiling = VK_IMAGE_TILING_OPTIMAL,
        .usage = usage,
        .sharingMode = VK_SHARING_MODE_EXCLUSIVE,
        .queueFamilyIndexCount = 0,
        .pQueueFamilyIndices = nullptr,
        .initialLayout = VK_IMAGE_LAYOUT_UNDEFINED,
    };
}

Generator::Target Generator::MakeTarget(VkFormat format, VkExtent2D size, VkImageUsageFlags usage) {
    Target target{.image = {}, .view = {}, .memory = {}, .extent = size};
    const auto info = ImageInfo(format, size, 1, usage | VK_IMAGE_USAGE_STORAGE_BIT);
    Require(vk.CreateImage(device, &info, nullptr, &target.image), "vkCreateImage");
    VkMemoryRequirements needs{};
    vk.GetImageMemoryRequirements(device, target.image, &needs);
    target.memory = Allocate(needs, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    Require(vk.BindImageMemory(device, target.image, target.memory, 0), "vkBindImageMemory");
    target.view = View(target.image, format, 0);
    return target;
}

void Generator::Drop(Target& target) {
    vk.DestroyImageView(device, target.view, nullptr);
    vk.DestroyImage(device, target.image, nullptr);
    vk.FreeMemory(device, target.memory, nullptr);
    target = {};
}

VkExtent2D Generator::LevelSize(std::uint32_t level) const {
    const VkExtent2D half = DivideUp(extent, 2);
    return {std::max(half.width >> level, 1u), std::max(half.height >> level, 1u)};
}

Generator::Generator(const Calls& calls, VkDevice device_,
                     const VkPhysicalDeviceMemoryProperties& memory, VkExtent2D extent_,
                     std::uint32_t max_pictures)
    : vk{calls}, device{device_}, memory_types{memory}, extent{extent_} {
    const VkSamplerCreateInfo sampler_info{
        .sType = VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO,
        .pNext = nullptr,
        .flags = 0,
        .magFilter = VK_FILTER_LINEAR,
        .minFilter = VK_FILTER_LINEAR,
        .mipmapMode = VK_SAMPLER_MIPMAP_MODE_NEAREST,
        .addressModeU = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeV = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .addressModeW = VK_SAMPLER_ADDRESS_MODE_CLAMP_TO_EDGE,
        .mipLodBias = 0.0f,
        .anisotropyEnable = VK_FALSE,
        .maxAnisotropy = 1.0f,
        .compareEnable = VK_FALSE,
        .compareOp = VK_COMPARE_OP_ALWAYS,
        .minLod = 0.0f,
        .maxLod = 0.0f,
        .borderColor = VK_BORDER_COLOR_FLOAT_OPAQUE_BLACK,
        .unnormalizedCoordinates = VK_FALSE,
    };
    Require(vk.CreateSampler(device, &sampler_info, nullptr, &sampler), "vkCreateSampler");

    std::array<VkDescriptorSetLayoutBinding, 5> bindings{};
    for (std::uint32_t i = 0; i < bindings.size(); ++i) {
        bindings[i] = {i,
                       i < 3    ? VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER
                       : i == 3 ? VK_DESCRIPTOR_TYPE_STORAGE_IMAGE
                                : VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                       1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
    }
    const VkDescriptorSetLayoutCreateInfo set_info{
        VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, nullptr, 0,
        static_cast<std::uint32_t>(bindings.size()), bindings.data()};
    Require(vk.CreateDescriptorSetLayout(device, &set_info, nullptr, &set_layout),
            "vkCreateDescriptorSetLayout");
    const VkPushConstantRange range{VK_SHADER_STAGE_COMPUTE_BIT, 0, 8};
    const VkPipelineLayoutCreateInfo layout_info{
        VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, nullptr, 0, 1, &set_layout, 1, &range};
    Require(vk.CreatePipelineLayout(device, &layout_info, nullptr, &layout),
            "vkCreatePipelineLayout");

    const std::array<std::span<const std::uint32_t>, PipelineCount> code{
        shaders::brightness, shaders::shrink, shaders::motion, shaders::smooth, shaders::between};
    for (std::size_t i = 0; i < code.size(); ++i) {
        const VkShaderModuleCreateInfo module_info{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO,
                                                   nullptr, 0, code[i].size_bytes(),
                                                   code[i].data()};
        VkShaderModule module{};
        Require(vk.CreateShaderModule(device, &module_info, nullptr, &module),
                "vkCreateShaderModule");
        const VkComputePipelineCreateInfo info{
            .sType = VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO,
            .pNext = nullptr,
            .flags = 0,
            .stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0,
                      VK_SHADER_STAGE_COMPUTE_BIT, module, "main", nullptr},
            .layout = layout,
            .basePipelineHandle = {},
            .basePipelineIndex = -1,
        };
        const VkResult made =
            vk.CreateComputePipelines(device, {}, 1, &info, nullptr, &pipelines[i]);
        vk.DestroyShaderModule(device, module, nullptr);
        Require(made, "vkCreateComputePipelines");
    }

    const std::uint32_t sets = max_pictures * Levels + 2 * Levels + 1;
    const std::array<VkDescriptorPoolSize, 3> sizes{{
        {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, sets * 3},
        {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, sets},
        {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, sets},
    }};
    const VkDescriptorPoolCreateInfo pool_info{
        VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, nullptr, 0, sets,
        static_cast<std::uint32_t>(sizes.size()), sizes.data()};
    Require(vk.CreateDescriptorPool(device, &pool_info, nullptr, &pool), "vkCreateDescriptorPool");

    const VkBufferCreateInfo buffer_info{
        VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, nullptr, 0, sizeof(Report),
        VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT,
        VK_SHARING_MODE_EXCLUSIVE, 0, nullptr};
    Require(vk.CreateBuffer(device, &buffer_info, nullptr, &report), "vkCreateBuffer");
    VkMemoryRequirements needs{};
    vk.GetBufferMemoryRequirements(device, report, &needs);
    report_memory = Allocate(needs, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                                        VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
    Require(vk.BindBufferMemory(device, report, report_memory, 0), "vkBindBufferMemory");
    void* mapped{};
    Require(vk.MapMemory(device, report_memory, 0, VK_WHOLE_SIZE, 0, &mapped), "vkMapMemory");
    report_data = static_cast<const Report*>(mapped);

    const auto allocate_sets = [this](std::span<VkDescriptorSet> into) {
        std::vector<VkDescriptorSetLayout> layouts(into.size(), set_layout);
        const VkDescriptorSetAllocateInfo info{
            VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, nullptr, pool,
            static_cast<std::uint32_t>(into.size()), layouts.data()};
        Require(vk.AllocateDescriptorSets(device, &info, into.data()), "vkAllocateDescriptorSets");
    };
    allocate_sets(motion_sets);
    allocate_sets(smooth_sets);
    allocate_sets({&blend_set, 1});
    for (std::uint32_t i = 0; i < Levels; ++i) {
        const VkExtent2D blocks = DivideUp(LevelSize(i), BlockSize);
        rough[i] = MakeTarget(MotionFormat, blocks, VK_IMAGE_USAGE_SAMPLED_BIT);
        smooth[i] = MakeTarget(MotionFormat, blocks, VK_IMAGE_USAGE_SAMPLED_BIT);
        Write(smooth_sets[i], {rough[i].view, {}, {}}, smooth[i].view);
    }
    result = MakeTarget(MotionFormat, extent, VK_IMAGE_USAGE_TRANSFER_SRC_BIT);
}

Generator::~Generator() {
    for (std::uint32_t i = 0; i < Levels; ++i) {
        Drop(rough[i]);
        Drop(smooth[i]);
    }
    Drop(result);
    vk.DestroyBuffer(device, report, nullptr);
    vk.FreeMemory(device, report_memory, nullptr);
    vk.DestroyDescriptorPool(device, pool, nullptr);
    for (const VkPipeline pipeline : pipelines) {
        vk.DestroyPipeline(device, pipeline, nullptr);
    }
    vk.DestroyPipelineLayout(device, layout, nullptr);
    vk.DestroyDescriptorSetLayout(device, set_layout, nullptr);
    vk.DestroySampler(device, sampler, nullptr);
}

void Generator::AddPicture(Picture& picture, VkImage image, VkFormat format) {
    picture = {};
    picture.color = View(image, format, 0);
    const auto info = ImageInfo(BrightnessFormat, LevelSize(0), Levels,
                                VK_IMAGE_USAGE_SAMPLED_BIT | VK_IMAGE_USAGE_STORAGE_BIT);
    Require(vk.CreateImage(device, &info, nullptr, &picture.pyramid), "vkCreateImage");
    VkMemoryRequirements needs{};
    vk.GetImageMemoryRequirements(device, picture.pyramid, &needs);
    picture.memory = Allocate(needs, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    Require(vk.BindImageMemory(device, picture.pyramid, picture.memory, 0), "vkBindImageMemory");
    std::array<VkDescriptorSetLayout, Levels> layouts;
    layouts.fill(set_layout);
    const VkDescriptorSetAllocateInfo set_info{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
                                               nullptr, pool, Levels, layouts.data()};
    Require(vk.AllocateDescriptorSets(device, &set_info, picture.sets.data()),
            "vkAllocateDescriptorSets");
    for (std::uint32_t i = 0; i < Levels; ++i) {
        picture.levels[i] = View(picture.pyramid, BrightnessFormat, i);
        Write(picture.sets[i], {i == 0 ? picture.color : picture.levels[i - 1], {}, {}},
              picture.levels[i]);
    }
}

void Generator::RemovePicture(Picture& picture) {
    for (const VkImageView view : picture.levels) {
        vk.DestroyImageView(device, view, nullptr);
    }
    vk.DestroyImage(device, picture.pyramid, nullptr);
    vk.FreeMemory(device, picture.memory, nullptr);
    vk.DestroyImageView(device, picture.color, nullptr);
    picture = {};
}

void Generator::Write(VkDescriptorSet set, std::array<VkImageView, 3> read, VkImageView written) {
    std::array<VkDescriptorImageInfo, 4> images;
    std::array<VkWriteDescriptorSet, 5> writes;
    std::uint32_t count = 0;
    const auto add = [&](std::uint32_t binding, VkDescriptorType type,
                         const VkDescriptorImageInfo* image, const VkDescriptorBufferInfo* buffer) {
        writes[count++] = {.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
                           .pNext = nullptr,
                           .dstSet = set,
                           .dstBinding = binding,
                           .dstArrayElement = 0,
                           .descriptorCount = 1,
                           .descriptorType = type,
                           .pImageInfo = image,
                           .pBufferInfo = buffer,
                           .pTexelBufferView = nullptr};
    };
    for (std::uint32_t i = 0; i < read.size(); ++i) {
        if (read[i] != VkImageView{}) {
            images[i] = {sampler, read[i], VK_IMAGE_LAYOUT_GENERAL};
            add(i, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, &images[i], nullptr);
        }
    }
    images[3] = {{}, written, VK_IMAGE_LAYOUT_GENERAL};
    add(3, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, &images[3], nullptr);
    const VkDescriptorBufferInfo buffer{report, 0, VK_WHOLE_SIZE};
    add(4, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, nullptr, &buffer);
    vk.UpdateDescriptorSets(device, count, writes.data(), 0, nullptr);
}

void Generator::Barrier(VkCommandBuffer commands) const {
    const VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr,
                                  VK_ACCESS_SHADER_WRITE_BIT, VK_ACCESS_SHADER_READ_BIT};
    vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                          VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &barrier, 0, nullptr, 0,
                          nullptr);
}

static VkImageMemoryBarrier FirstUse(VkImage image) {
    return {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            nullptr,
            0,
            VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT,
            VK_IMAGE_LAYOUT_UNDEFINED,
            VK_IMAGE_LAYOUT_GENERAL,
            VK_QUEUE_FAMILY_IGNORED,
            VK_QUEUE_FAMILY_IGNORED,
            image,
            {VK_IMAGE_ASPECT_COLOR_BIT, 0, VK_REMAINING_MIP_LEVELS, 0, 1}};
}

void Generator::Run(VkCommandBuffer commands, Pipeline pipeline, VkDescriptorSet set,
                    VkExtent2D size, std::array<std::int32_t, 2> settings) {
    const VkExtent2D groups = DivideUp(size, GroupSize);
    vk.CmdBindPipeline(commands, VK_PIPELINE_BIND_POINT_COMPUTE, pipelines[pipeline]);
    vk.CmdBindDescriptorSets(commands, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &set, 0,
                             nullptr);
    vk.CmdPushConstants(commands, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, sizeof(settings),
                        settings.data());
    vk.CmdDispatch(commands, groups.width, groups.height, 1);
}

void Generator::Prepare(VkCommandBuffer commands, Picture& picture) {
    if (picture.is_fresh) {
        const auto barrier = FirstUse(picture.pyramid);
        vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                              VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 1,
                              &barrier);
        picture.is_fresh = false;
    }
    for (std::uint32_t i = 0; i < Levels; ++i) {
        Run(commands, i == 0 ? Brightness : Shrink, picture.sets[i], LevelSize(i));
        Barrier(commands);
    }
}

void Generator::Between(VkCommandBuffer commands, const Picture& before, const Picture& after) {
    if (is_fresh) {
        std::vector<VkImageMemoryBarrier> barriers{FirstUse(result.image)};
        for (std::uint32_t i = 0; i < Levels; ++i) {
            barriers.push_back(FirstUse(rough[i].image));
            barriers.push_back(FirstUse(smooth[i].image));
        }
        vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                              VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr,
                              static_cast<std::uint32_t>(barriers.size()), barriers.data());
        is_fresh = false;
    }
    vk.CmdFillBuffer(commands, report, 0, VK_WHOLE_SIZE, 0);
    const VkMemoryBarrier cleared{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr,
                                  VK_ACCESS_TRANSFER_WRITE_BIT,
                                  VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT};
    vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_TRANSFER_BIT,
                          VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &cleared, 0, nullptr, 0,
                          nullptr);
    for (std::uint32_t i = Levels; i-- > 0;) {
        // The coarsest level has nothing above it; its shader does not read that binding's data.
        const VkImageView above = smooth[std::min(i + 1, Levels - 1)].view;
        Write(motion_sets[i], {before.levels[i], after.levels[i], above}, rough[i].view);
        Run(commands, Motion, motion_sets[i], rough[i].extent, {i == Levels - 1, i == 0});
        Barrier(commands);
        Run(commands, Smooth, smooth_sets[i], smooth[i].extent);
        Barrier(commands);
    }
    Write(blend_set, {before.color, after.color, smooth[0].view}, result.view);
    Run(commands, Blend, blend_set, extent);
    const VkMemoryBarrier done{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr,
                               VK_ACCESS_SHADER_WRITE_BIT,
                               VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_HOST_READ_BIT};
    vk.CmdPipelineBarrier(commands, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                          VK_PIPELINE_STAGE_TRANSFER_BIT | VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &done,
                          0, nullptr, 0, nullptr);
}

Generator::Report Generator::LastReport() const {
    return *report_data;
}

} // namespace framegen
