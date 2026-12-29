// SPDX-FileCopyrightText: 2026 Rajinder Singh
// SPDX-License-Identifier: GPL-2.0-or-later
// See LICENSE in the project root for the full license text.

#pragma once

#include <array>
#include <cstdint>
#include <vector>

#include "vulkan_calls.h"

namespace framegen {

/// Draws the frame between two others from the pictures alone, with compute shaders. It needs
/// nothing from the game or its engine, so it works the same for all of them.
class Generator {
public:
    static constexpr std::uint32_t Levels = 5;

    /// A frame and what the motion search needs of it. The frame itself belongs to the caller and
    /// has to be in the general layout whenever it is used here.
    struct Picture {
        VkImageView color{};
        VkImage pyramid{};
        VkDeviceMemory memory{};
        std::array<VkImageView, Levels> levels{};
        std::array<VkDescriptorSet, Levels> sets{};
        bool is_fresh{true};
    };

    struct Report {
        std::uint32_t pixels{};
        std::uint32_t unexplained{};

        /// How much of the picture no motion explains, from 0 to 1.
        [[nodiscard]] double Share() const {
            return pixels ? static_cast<double>(unexplained) / pixels : 0.0;
        }
    };

    Generator(const Calls& calls, VkDevice device, const VkPhysicalDeviceMemoryProperties& memory,
              VkExtent2D extent, std::uint32_t max_pictures);
    ~Generator();
    Generator(const Generator&) = delete;
    Generator& operator=(const Generator&) = delete;

    /// Formats whose values are stored the way the eye sees them, which blending relies on.
    static bool IsSupported(VkFormat format, VkExtent2D extent);

    void AddPicture(Picture& picture, VkImage image, VkFormat format);
    void RemovePicture(Picture& picture);

    /// Records the preparation of a new frame. Once per frame, before Between.
    void Prepare(VkCommandBuffer commands, Picture& picture);
    /// Records the frame between two prepared ones. Only one of these may be in flight.
    void Between(VkCommandBuffer commands, const Picture& before, const Picture& after);

    /// The result, in the general layout, once the commands have run.
    [[nodiscard]] VkImage Result() const {
        return result.image;
    }
    [[nodiscard]] Report LastReport() const;

private:
    struct Target {
        VkImage image{};
        VkImageView view{};
        VkDeviceMemory memory{};
        VkExtent2D extent{};
    };

    enum Pipeline { Brightness, Shrink, Motion, Smooth, Blend, PipelineCount };

    void Require(VkResult value, const char* what) const;
    VkDeviceMemory Allocate(const VkMemoryRequirements& needs, VkMemoryPropertyFlags wanted) const;
    Target MakeTarget(VkFormat format, VkExtent2D size, VkImageUsageFlags usage);
    void Drop(Target& target);
    VkImageView View(VkImage image, VkFormat format, std::uint32_t level) const;
    void Write(VkDescriptorSet set, std::array<VkImageView, 3> read, VkImageView written);
    void Run(VkCommandBuffer commands, Pipeline pipeline, VkDescriptorSet set, VkExtent2D size,
             std::array<std::int32_t, 2> settings = {});
    void Barrier(VkCommandBuffer commands) const;
    [[nodiscard]] VkExtent2D LevelSize(std::uint32_t level) const;

    const Calls& vk;
    VkDevice device;
    VkPhysicalDeviceMemoryProperties memory_types;
    VkExtent2D extent;
    VkSampler sampler{};
    VkDescriptorSetLayout set_layout{};
    VkPipelineLayout layout{};
    VkDescriptorPool pool{};
    std::array<VkPipeline, PipelineCount> pipelines{};
    std::array<Target, Levels> rough{};
    std::array<Target, Levels> smooth{};
    std::array<VkDescriptorSet, Levels> motion_sets{};
    std::array<VkDescriptorSet, Levels> smooth_sets{};
    VkDescriptorSet blend_set{};
    Target result{};
    bool is_fresh{true};
    VkBuffer report{};
    VkDeviceMemory report_memory{};
    const Report* report_data{};
};

} // namespace framegen
