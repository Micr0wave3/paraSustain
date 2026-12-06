# paraSustain firmware (Raspberry Pi Pico SDK 2.x).  Build:
#   cmake -B build -G Ninja -DPICO_SDK_PATH=<sdk>      (or -DPICO_SDK_FETCH_FROM_GIT=ON to download it)
#   cmake --build build                                 -> build/parasustain.uf2
cmake_minimum_required(VERSION 3.13)

set(PICO_BOARD pico CACHE STRING "Board type")         # same flash (W25Q16, 2 MB) and 12 MHz crystal as the Pico
include(pico_sdk_import.cmake)

project(parasustain C CXX ASM)
set(CMAKE_C_STANDARD 11)
pico_sdk_init()

add_executable(parasustain
    src/main.c
    src/audio_io.c
    src/dsp.c
    src/controls.c
    src/params.c
    src/console.c
)
pico_generate_pio_header(parasustain ${CMAKE_CURRENT_LIST_DIR}/src/i2s.pio)
target_include_directories(parasustain PRIVATE ${CMAKE_CURRENT_LIST_DIR}/src)
target_compile_options(parasustain PRIVATE -Wall -Wextra -Wno-unused-parameter)
target_link_libraries(parasustain
    pico_stdlib
    pico_multicore
    pico_flash
    pico_bootrom
    hardware_pio
    hardware_pwm
    hardware_adc
    hardware_flash
    hardware_sync
    hardware_clocks
    m
)
pico_enable_stdio_usb(parasustain 1)
pico_enable_stdio_uart(parasustain 0)
pico_add_extra_outputs(parasustain)
