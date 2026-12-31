#ifndef ORGANTRANSIT_PEAK_WINDOW_H
#define ORGANTRANSIT_PEAK_WINDOW_H

#include <algorithm>
#include <cstdint>

class PeakWindow {
 public:
  static constexpr uint32_t kCapacity = 3000;

  void add(uint32_t now, float magnitude) {
    samples_[head_] = {++next_id_, now, magnitude};
    head_ = (head_ + 1) % kCapacity;
    if (count_ < kCapacity) ++count_;
  }

  float current(uint32_t now, uint32_t window_ms, uint32_t &through) const {
    float peak = 0;
    through = uploaded_through_;
    for (uint32_t i = 0; i < count_; ++i) {
      const uint32_t index = (head_ + kCapacity - count_ + i) % kCapacity;
      const Sample &sample = samples_[index];
      if (static_cast<uint32_t>(now - sample.ms) > window_ms || sample.id <= uploaded_through_) continue;
      peak = std::max(peak, sample.magnitude);
      through = std::max<uint32_t>(through, sample.id);
    }
    return peak;
  }

  void markUploaded(uint32_t through) {
    uploaded_through_ = std::max<uint32_t>(uploaded_through_, through);
  }

 private:
  struct Sample { uint32_t id; uint32_t ms; float magnitude; };
  Sample samples_[kCapacity]{};
  uint32_t head_ = 0;
  uint32_t count_ = 0;
  uint32_t next_id_ = 0;
  uint32_t uploaded_through_ = 0;
};

#endif
