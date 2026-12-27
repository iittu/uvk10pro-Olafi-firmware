cmake_minimum_required(VERSION 3.22)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS ON)


if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE "Debug")
endif()


# Enable compile command to ease indexing with e.g. clangd
set(CMAKE_EXPORT_COMPILE_COMMANDS TRUE)

project(TonTo VERSION 1.0.2)
message("Build type: " ${CMAKE_BUILD_TYPE})

enable_language(C ASM)

option(DEV "Prepare the rolling Fusion development firmware" OFF)

find_package(Git QUIET)
set(BUILD_COMMIT "unknown")
if(GIT_FOUND AND EXISTS "${CMAKE_SOURCE_DIR}/.git")
    execute_process(
        COMMAND "${GIT_EXECUTABLE}" rev-parse --short HEAD
        WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
        OUTPUT_VARIABLE BUILD_COMMIT
        OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET
    )
    if(NOT BUILD_COMMIT)
        set(BUILD_COMMIT "unknown")
    endif()
endif()

if(ENABLE_FEAT_F4HWN)
    if(NOT AUTHOR_STRING_1)
        set(AUTHOR_STRING_1 "EGZUMER")
    endif()
    if(NOT AUTHOR_STRING_2)
        set(AUTHOR_STRING_2 "F4HWN")
    endif()
    if(NOT VERSION_STRING_1)
        set(VERSION_STRING_1 "v0.22")
    endif()
    if(NOT VERSION_STRING_2)
        set(VERSION_STRING_2 "v4.2")
    endif()
    if(NOT EDITION_STRING)
        set(EDITION_STRING "Custom")
    endif()
    if(NOT AUTHOR_STRING)
        set(AUTHOR_STRING "${AUTHOR_STRING_1}+${AUTHOR_STRING_2}")
    endif()
    if(NOT VERSION_STRING)
        set(VERSION_STRING ${VERSION_STRING_2})
    endif()
else()
    if(NOT AUTHOR_STRING)
        set(AUTHOR_STRING "EGZUMER")
    endif()
    if(NOT VERSION_STRING)
        set(VERSION_STRING "NOGIT")
    endif()
endif()

if(TARGET)
    set(EXE_NAME ${TARGET})
else()
    set(EXE_NAME "firmware")
endif()

if(DEV)
    if(NOT "${TARGET}" STREQUAL "f4hwn.fusion")
        message(FATAL_ERROR "DEV is only supported for the Fusion target")
    endif()
    set(DISPLAY_VERSION_STRING_2 "${VERSION_STRING_2} Dev")
else()
    set(DISPLAY_VERSION_STRING_2 "${VERSION_STRING_2}")
endif()

message("EXE_NAME = " ${EXE_NAME})
message("Development build = " ${DEV})

add_executable(${EXE_NAME})

add_subdirectory(Drivers)
add_subdirectory(Middlewares)
add_subdirectory(Core)
add_subdirectory(App)

target_link_libraries(${EXE_NAME} Core App)

find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(PRINTF_FORMAT_CHECK_ARGS
    --source-root "${CMAKE_SOURCE_DIR}/App"
)
if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    list(APPEND PRINTF_FORMAT_CHECK_ARGS --define DEBUG)
endif()
add_custom_target(check_printf_formats
    COMMAND "${Python3_EXECUTABLE}"
            "${CMAKE_SOURCE_DIR}/cmake/check_printf_formats.py"
            ${PRINTF_FORMAT_CHECK_ARGS}
    DEPENDS "${CMAKE_SOURCE_DIR}/cmake/check_printf_formats.py"
    COMMENT "Validating minimal printf formats"
    VERBATIM
)
add_dependencies(${EXE_NAME} check_printf_formats)

target_compile_definitions(${EXE_NAME} PRIVATE $<$<CONFIG:Debug>:DEBUG>)
target_link_libraries(${EXE_NAME} ${TOOLCHAIN_LINK_LIBRARIES})

if(ENABLE_LTO)
    # LTO runs at link time: the link step needs -flto too, or GCC falls back
    # to an implicit, serial LTO driven by the link-line options only.
    target_compile_options(${EXE_NAME} PRIVATE -flto=auto)
    target_link_options(${EXE_NAME} PRIVATE -flto=auto)
    # The multiboot RAM stub must stay a plain object: check_mb_ramfunc.cmake
    # inspects its .MBRamFunc input section in the map, and LTO would merge
    # it into an ltrans unit.
    set_source_files_properties(${CMAKE_SOURCE_DIR}/App/driver/mb_flash.c
        PROPERTIES COMPILE_OPTIONS "-fno-lto")
endif()

if(ENABLE_OLAFI)
    if(NOT ENABLE_K10 OR NOT ENABLE_K10_ZH OR NOT ENABLE_FEAT_F4HWN_OVERLAY_APPS)
        message(FATAL_ERROR "Olafi requires the bilingual K10 board and app loader")
    endif()
    # Keep hot menu, key and radio globals close enough for GCC's Thumb-1
    # section anchors. CMake de-duplicates these sources from App/.
    target_sources(${EXE_NAME} PRIVATE App/functions.c App/app/menu.c App/ui/menu.c
        App/app/main.c App/ui/helper.c App/app/k10_cps.c App/app/k10_aprs.c)
    target_sources(${EXE_NAME} PRIVATE App/olafi_float.c App/olafi_div.s)
    set_source_files_properties(App/olafi_float.c PROPERTIES COMPILE_OPTIONS "-fno-lto")
    # One LTO unit can address adjacent globals from a shared Thumb base
    # register. Per-variable sections prevent GCC from forming those anchors.
    # GCC 13.3 emits smaller Thumb-1 dispatch code without bit tests and
    # pressure scheduling. Keep large menu/serial helpers out of line.
    set(OLAFI_SIZE -fno-sched-pressure -fno-bit-tests -fno-inline-small-functions -mbranch-cost=5 -fno-tree-scev-cprop -fno-ipa-ra -fno-tree-loop-ivcanon --param=case-values-threshold=8)
    target_compile_options(${EXE_NAME} PRIVATE ${OLAFI_SIZE} -Oz -finline-limit=360 -fno-move-loop-invariants -fno-tree-loop-im
        -fno-tree-forwprop -fno-tree-dominator-opts -fno-data-sections -fsection-anchors)
    # Core/startup_py32f071xx.s already provides reset, data/BSS and
    # __libc_init_array. Omit the hosted CRT and its unused teardown code.
    target_link_options(${EXE_NAME} PRIVATE -nostartfiles)
    # LTO pointer analysis reduces the Olafi image on the 120 KiB target.
    target_link_options(${EXE_NAME} PRIVATE ${OLAFI_SIZE} -Oz -finline-limit=360 -fno-data-sections -fsection-anchors -fipa-pta -flto-partition=one -Wl,--sort-section=alignment)
    set(lcd_header "${CMAKE_CURRENT_BINARY_DIR}/olafi_lcd.h")
    set(lcd_pack "${CMAKE_CURRENT_BINARY_DIR}/OlafiLCD.bin")
    add_custom_command(OUTPUT "${lcd_header}" "${lcd_pack}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/pack_olafi_lcd.py"
                "${lcd_pack}" --header "${lcd_header}"
        DEPENDS tools/pack_olafi_lcd.py App/ui/menu.c App/ui/menu_list.def App/ui/olafi_menu.inc App/ui/helper.c App/apps/olafi_sat/sgp4.ops App/ui/fonts/losehu/gb2312.dat App/ui/fonts/losehu/pinyin.txt
        VERBATIM)
    target_sources(${EXE_NAME} PRIVATE "${lcd_header}")
    set(views "${CMAKE_CURRENT_BINARY_DIR}/olafi_views.h")
    add_custom_command(OUTPUT "${views}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/olafi_views.py" "${views}"
        DEPENDS tools/olafi_views.py App/ui/menu.c App/ui/menu.h App/ui/menu_list.def
                App/ui/olafi_menu.inc "${lcd_header}" "${CMAKE_BINARY_DIR}/compile_commands.json"
        VERBATIM)
    target_sources(${EXE_NAME} PRIVATE "${views}")
    target_include_directories(${EXE_NAME} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
elseif(ENABLE_K10_ZH)
    if(ENABLE_FEAT_F4HWN_SCAN_PROGRESS)
        # Limit link padding in bilingual builds with the larger scan display.
        target_link_options(${EXE_NAME} PRIVATE -Wl,--sort-section=alignment)
        if(ENABLE_LTO)
            target_link_options(${EXE_NAME} PRIVATE -flto-partition=one)
        endif()
    endif()
    set(font_resource_header "${CMAKE_CURRENT_BINARY_DIR}/k10_font_resource.h")
    add_custom_command(OUTPUT "${font_resource_header}" "${CMAKE_CURRENT_BINARY_DIR}/K10Font.app"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/pack_k10_font.py" --header "${font_resource_header}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/pack_k10_font.py" "${CMAKE_CURRENT_BINARY_DIR}/K10Font.app"
        DEPENDS tools/pack_k10_font.py App/ui/k10_zh_font.inc App/apps/pack_app.py
                App/ui/fonts/k10-zh/pinyin-runs.txt App/apps/app_overlay.h App/apps/app_api.h VERBATIM)
    target_sources(${EXE_NAME} PRIVATE "${font_resource_header}")
    target_include_directories(${EXE_NAME} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
endif()

# Generate map file
target_link_options(${EXE_NAME} PRIVATE "-Wl,-Map=${EXE_NAME}.map")

# Add the map file to the list of files to be removed with 'clean' target
set_target_properties(${EXE_NAME} PROPERTIES ADDITIONAL_CLEAN_FILES ${EXE_NAME}.map)

# Force linker to ignore RWX segment warning even if cache exists
target_link_options(${EXE_NAME} PRIVATE -Wl,--no-warn-rwx-segment)

# ENABLE_NO_HEAP: no malloc/sbrk is linked (libc is discarded in py32f071xb.ld),
# so the reserved heap is dead weight. Zero it to reclaim ~512 B of RAM. This is
# a global toolchain optimization, independent of multiboot. The linker script
# reads __min_heap_size when defined, else keeps its 0x200 default.
if(ENABLE_NO_HEAP)
    target_link_options(${EXE_NAME} PRIVATE "-Wl,--defsym=__min_heap_size=0")
endif()

# Firmware assets: the GNU build-id (MD5 of the linked output) ties the asset
# pack to this exact build. The linker script keeps the note in FLASH.
if(ENABLE_FEAT_F4HWN_FW_ASSETS)
    target_link_options(${EXE_NAME} PRIVATE "-Wl,--build-id=md5")
endif()

# -----------------------------------
#  Post build processing
#

# The restore stub executes while application flash is unavailable. Reject an
# overlay build if the linked stub branches outside its RAM section or if its
# input section refers to any external code/data. This is deliberately a hard
# build gate: either condition could make a restore unrecoverable without DFU.
if(ENABLE_FEAT_F4HWN_MULTIBOOT_OVERLAY)
    add_custom_command(
        TARGET ${EXE_NAME}
        POST_BUILD
        COMMAND ${CMAKE_COMMAND}
                "-DOBJDUMP=${CMAKE_OBJDUMP}"
                "-DELF=$<TARGET_FILE:${EXE_NAME}>"
                "-DMAP=${CMAKE_CURRENT_BINARY_DIR}/${EXE_NAME}.map"
                "-DBINARY_DIR=${CMAKE_CURRENT_BINARY_DIR}"
                -P "${CMAKE_SOURCE_DIR}/cmake/check_mb_ramfunc.cmake"
        COMMENT "Checking multiboot RAM stub isolation"
        VERBATIM
    )
endif()

# Generate .bin file
if(ENABLE_FEAT_F4HWN_FW_ASSETS)
    # The firmware image (.image.bin) leaves out the .fw_assets section, which
    # becomes the asset pack (.assets.bin). The release .bin is the package of
    # both, flashed by UV Studio (image through the bootloader, then the pack).
    add_custom_command(
        TARGET ${EXE_NAME}
        POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -O binary -R .fw_assets ${EXE_NAME}.elf ${EXE_NAME}.image.bin
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/cmake/pack_fw_assets.py"
                --elf ${EXE_NAME}.elf
                --image ${EXE_NAME}.image.bin
                --pack ${EXE_NAME}.assets.bin
                --out ${EXE_NAME}.bin
        COMMENT "Generating .bin file (firmware image + asset pack)"
        VERBATIM
    )
else()
    add_custom_command(
        TARGET ${EXE_NAME}
        POST_BUILD
        COMMAND ${CMAKE_OBJCOPY} -O binary ${EXE_NAME}.elf ${EXE_NAME}.bin
        COMMENT "Generating .bin file"
    )
endif()

if(DEV)
    add_custom_command(
        TARGET ${EXE_NAME}
        POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
                "${CMAKE_CURRENT_BINARY_DIR}/${EXE_NAME}.bin"
                "${CMAKE_SOURCE_DIR}/archive/f4hwn.fusion.development.bin"
        COMMENT "Preparing archive/f4hwn.fusion.development.bin"
    )
endif()

# Generate .hex file
add_custom_command(
    TARGET ${EXE_NAME}
    POST_BUILD
    COMMAND ${CMAKE_OBJCOPY} -O ihex -R .fw_assets ${EXE_NAME}.elf ${EXE_NAME}.hex
    COMMENT "Generating .hex file"
)

# Pack
# TODO: Incorparate venv?
# if(ENABLE_FEAT_F4HWN)
#     add_custom_command(
#         TARGET ${EXE_NAME}
#         POST_BUILD
#         COMMAND python ${CMAKE_SOURCE_DIR}/fw-pack.py ${TARGET_ELF} ${AUTHOR_STRING_2} ${VERSION_STRING_2} ${EXE_NAME}.packed.bin
#         COMMENT "Generating packed binary"
#     )
# else()
#     add_custom_command(
#         TARGET ${EXE_NAME}
#         POST_BUILD
#         COMMAND python ${CMAKE_SOURCE_DIR}/fw-pack.py ${TARGET_ELF} ${AUTHOR_STRING} ${VERSION_STRING} ${EXE_NAME}.packed.bin
#         COMMENT "Generating packed binary"
#     )
# endif()
