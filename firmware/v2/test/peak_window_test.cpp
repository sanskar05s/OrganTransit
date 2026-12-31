#include "../peak_window.h"

#include <cassert>

int main() {
  // A failed upload does not acknowledge the sample; a successful one does.
  PeakWindow retry;
  retry.add(1000, 1.8f);
  uint32_t through = 0;
  assert(retry.current(2000, 60000, through) == 1.8f);
  assert(through == 1);
  assert(retry.current(3000, 60000, through) == 1.8f);  // failed attempt retained
  retry.markUploaded(through);
  assert(retry.current(4000, 60000, through) == 0.0f);

  // Values older than the 60-second window do not contribute.
  PeakWindow capped;
  capped.add(1000, 2.0f);
  capped.add(61001, 1.2f);
  assert(capped.current(61001, 60000, through) == 1.2f);

  // Only the acknowledged prefix is reset; later samples remain pending.
  PeakWindow partial;
  partial.add(10, 1.4f);
  partial.add(20, 1.7f);
  assert(partial.current(30, 60000, through) == 1.7f);
  partial.markUploaded(1);
  assert(partial.current(30, 60000, through) == 1.7f);
  assert(through == 2);
}
