#pragma once

#include <cstdint>

namespace rover {

class CameraStreamer {
public:
    CameraStreamer();

    bool begin();
    bool startStreamServer();
    bool setResolution(bool useVga);
    bool isInitialized() const { return initialized_; }

private:
    void* streamHttpd_;
    bool initialized_;
};

}  // namespace rover
