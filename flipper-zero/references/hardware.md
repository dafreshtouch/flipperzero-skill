# Hardware: GPIO header, peripherals, buses, USB/BLE, modules

What's here: the external GPIO header (pinout, electrical limits, who owns which pin), and the app-facing `furi_hal_*` / service APIs for GPIO, interrupts, 5 V, UART, I2C, SPI, ADC, PWM, 1-Wire, speaker, LEDs/vibro, USB HID, BLE beacons and expansion modules. Read it before writing or reviewing any `.fap` that touches hardware, or when a user asks "what can I wire to pin N". All snippets compile against the official SDK (API 88.2) and also against Momentum (87.1) and Unleashed (88.26); none were run on a device, so runtime behaviour comes from reading the source.

## Contents

- Wiring: [1 Pinout](#1-pinout) · [2 Electrical limits and power rails](#2-electrical-limits-and-power-rails) · [3 Pin ownership and conflicts](#3-pin-ownership-and-conflicts)
- Pins: [4 GPIO](#4-gpio) · [5 Interrupts](#5-interrupts-exti) · [6 5 V output (OTG)](#6-5-v-output-otg)
- Buses and peripherals: [7 UART](#7-uart-furihalserial) · [8 I2C](#8-i2c) · [9 SPI](#9-spi) · [10 ADC](#10-adc) · [11 PWM](#11-pwm) · [12 1-Wire](#12-1-wire)
- Built-in I/O: [13 Speaker](#13-speaker) · [14 LEDs, vibro, backlight](#14-leds-vibro-backlight-notificationapp) · [15 USB HID](#15-usb-hid) · [16 BLE extra beacon](#16-ble-extra-beacon)
- Modules and examples: [17 Expansion modules and the Wi-Fi devboard](#17-expansion-modules-and-the-wi-fi-devboard) · [18 Complete example: LED and button](#18-complete-example-blink-an-led-read-a-button)
- Reference: [19 Variant notes (Momentum / Unleashed)](#19-variant-notes-momentum--unleashed) · [20 Source pointers](#20-source-pointers)

Includes: `#include <furi.h>` and `#include <furi_hal.h>` cover GPIO, serial, I2C, SPI, ADC, speaker, light, vibro, USB, HID and BT. Services need their own headers: `<expansion/expansion.h>`, `<power/power_service/power.h>`, `<notification/notification_messages.h>`, `<one_wire/one_wire_host.h>`, `<extra_beacon.h>`, and `furi_hal_pwm.h` comes in via `furi_hal_resources.h`.

## 1. Pinout

There are 18 pins, numbered on the case. The top row is 1–9 and the bottom row is 10–18. Source: `targets/f7/furi_hal/furi_hal_resources.c` (`gpio_pins[]`).

| Pin | Label | MCU | Handle (`const GpioPin`) | ADC ch | Other functions | EXTI line (shared with) |
|---|---|---|---|---|---|---|
| 1 | 5V | – | – | – | OTG boost output, see §6 | – |
| 2 | A7 | PA7 | `gpio_ext_pa7` | 12 | **PWM** `FuriHalPwmOutputIdTim1PA7`, SPI MOSI, external IR TX | 7 (PB7 = expansion RX detect) |
| 3 | A6 | PA6 | `gpio_ext_pa6` | 11 | SPI MISO | 6 (**Down button**) |
| 4 | A4 | PA4 | `gpio_ext_pa4` | 9 | **PWM** `FuriHalPwmOutputIdLptim2PA4`, SPI CS | 4 (free) |
| 5 | B3 | PB3 | `gpio_ext_pb3` | – | SPI SCK | 3 (**OK button**) |
| 6 | B2 | PB2 | `gpio_ext_pb2` | – | – | 2 (NFC IRQ while NFC is active) |
| 7 | C3 | PC3 | `gpio_ext_pc3` | 4 | (Momentum: alt SPI CS) | 3 (**OK button**) |
| 8 | GND | | | | | |
| 9 | 3V3 | – | – | – | 3.3 V supply, always on | – |
| 10 | SWC | PA14 | `gpio_swclk` | – | SWD clock (debugger) | – |
| 11 | GND | | | | | |
| 12 | SIO | PA13 | `gpio_swdio` | – | SWD data (debugger) | – |
| 13 | TX | PB6 | `gpio_usart_tx` | – | **USART1 TX** (default log output) | 6 (Down button) |
| 14 | RX | PB7 | `gpio_usart_rx` | – | **USART1 RX** (default expansion listener) | 7 |
| 15 | C1 | PC1 | `gpio_ext_pc1` | 2 | **LPUART TX**, **I2C SDA** | 1 (free) |
| 16 | C0 | PC0 | `gpio_ext_pc0` | 1 | **LPUART RX**, **I2C SCL** | 0 (expansion detect if set to LPUART) |
| 17 | 1W | PB14 | `gpio_ibutton` | – | iButton contact, 1-Wire, on-board pull-up | 14 (free) |
| 18 | GND | | | | | |

- To look a pin up at runtime, use `furi_hal_resources_pin_by_name("PA7")` or `furi_hal_resources_pin_by_number(2)`, which return a `const GpioPinRecord*` with `.pin`, `.name`, `.channel` (ADC), `.pwm_output`, `.number` and `.debug`, or NULL. `furi_hal_resources_get_ext_pin_number(&gpio_ext_pc3)` returns 7, or -1 if the pin is not on the header.
- Pins 10, 12, 13, 14 and 17 are flagged `.debug = true`. The GPIO app's manual control never lists them. The `gpio` CLI command lists them only with Settings → System → Debug on, and asks for confirmation before driving them. If you reconfigure 10 or 12, an attached SWD debugger (such as the Wi-Fi devboard) can't attach.
- `gpio_pins[]` also lists **PB8 (speaker)** and **PB9 (internal IR LED)** with number 0, under the source comment "Dangerous pins, may damage hardware". Never drive them as plain GPIO: a DC level holds current through the speaker or IR LEDs. Use the speaker and infrared APIs instead.
- At boot every non-debug header pin is set to `GpioModeAnalog` (high-Z, input buffer off), which is the lowest-power and safest state. Leave pins in that state when your app exits (see §4).

## 2. Electrical limits and power rails

- **Logic is 3.3 V.** The MCU is an STM32WB55 running at 3.3 V, so outputs swing 0–3.3 V. Wire TX→RX and RX→TX, and always share GND.
- **5 V inputs:** the firmware sources don't document per-pin 5 V tolerance, and the official GPIO docs page couldn't be fetched while this was written. Treat every pin as 3.3 V-only unless you have checked docs.flipper.net. By the general STM32 rule, "FT" pins tolerate 5 V only as *digital inputs with the internal pull-up/down off*. They do not tolerate it in analog mode (the idle state Flipper parks pins in) or as ADC inputs. Use a divider or level shifter for 5 V signals.
- **Output current:** STM32 I/Os are rated about 20 mA absolute maximum per pin (MCU datasheet). Design for a few mA: LEDs need a series resistor of 330 Ω or more. Relays, motors, buzzers and LED strips must go through a transistor or MOSFET.
- **3V3 (pin 9)** is always on while Flipper runs, and it shares its supply with the **microSD card**. Flipper's devboard guide says to *power Flipper off before plugging a module in*, because inrush into a large capacitive load can corrupt the SD card. Unleashed's `documentation/SIM800.md` puts pin 9 at 1.2 A.
- **5V (pin 1)** comes from the BQ25896 charger's OTG boost and is **off on battery by default** (see §6). While enabling, the HAL sets the boost current limit to 2.15 A for about 30 ms to ride out inrush, then drops it to **1.4 A**. A boost fault (overload or short) switches the rail off, and `furi_hal_power_check_otg_fault()` reports it. Unleashed's docs put pin 1 at 1.2 A and note that thousands of µF of bulk capacitance can brown the boost out on enable, so retry. The sources don't say what pin 1 does while USB is plugged in, so measure before you attach anything that only tolerates 3.3 V.

## 3. Pin ownership and conflicts

Most hardware crashes and "it works only sometimes" bugs come from two drivers claiming one resource. Check this table before choosing pins.

| Resource | Shared with / owned by | Consequence and what to do |
|---|---|---|
| USART (pins 13/14) | **System log output** (Settings → System log device, default USART at 230400) and the **expansion listener** (Settings → Expansion Modules → Listen UART, default USART) | `furi_hal_serial_control_acquire` pauses logging and restores it on release. Call `expansion_disable()` *before* acquiring and `expansion_enable()` *after* releasing, which is the documented contract in `expansion.h`. Otherwise a connected module keeps the port and `acquire` returns NULL. Without an app, pin 13 carries log text. |
| LPUART (15/16) | External I2C (same pins), ADC ch1/2 | Use one function at a time. LPUART can also be chosen as the expansion or log port. |
| External SPI (2,3,4,5) | Bus R is shared with the **CC1101 (Sub-GHz) and NFC chip**. PWM sits on PA7/PA4, ADC on PA7/PA6/PA4. | `furi_hal_spi_acquire` locks the bus mutex: keep transactions short and never hold the bus across UI waits. |
| TIM1 (PWM on PA7) | Infrared, LF RFID, iButton, NFC timers | `furi_hal_bus_enable` `furi_check`s if TIM1 is already on. Don't start PA7 PWM while those features run, and check `furi_hal_pwm_is_running()` first. |
| EXTI line *n* | **One callback per pin number across all ports** (PA3, PB3, PC3 and PH3 share line 3) | See §5. Lines 3, 6, 10, 11, 12 and 13 always belong to the buttons, line 7 belongs to the expansion listener by default, and line 2 to NFC while it runs. |
| Speaker (TIM16) | Notification service sounds | Hold it only while playing (§13). |
| Internal I2C (`furi_hal_i2c_handle_power`) | Charger, fuel gauge, LED driver | Never use it from apps. `furi_hal_light_*` goes through it, so it can't be called from an ISR. |
| SD/display SPI (`furi_hal_spi_bus_handle_sd_*`, `_display`) | Storage and GUI | Exported, but don't touch them. |

## 4. GPIO

```c
void furi_hal_gpio_init(const GpioPin* gpio, GpioMode mode, GpioPull pull, GpioSpeed speed);
void furi_hal_gpio_init_simple(const GpioPin* gpio, GpioMode mode);   // = GpioPullNo, GpioSpeedLow
void furi_hal_gpio_init_ex(const GpioPin*, GpioMode, GpioPull, GpioSpeed, GpioAltFn); // alt functions
static inline void furi_hal_gpio_write(const GpioPin* gpio, bool state); // BSRR, atomic, ISR-safe
static inline bool furi_hal_gpio_read(const GpioPin* gpio);              // IDR
```

- `GpioMode` values: `GpioModeInput`, `GpioModeOutputPushPull`, `GpioModeOutputOpenDrain`, `GpioModeAltFunctionPushPull`, `GpioModeAltFunctionOpenDrain`, `GpioModeAnalog`, `GpioModeInterruptRise`, `GpioModeInterruptFall`, `GpioModeInterruptRiseFall`, and `GpioModeEvent*` (not useful for apps).
- `GpioPull`: `GpioPullNo`, `GpioPullUp`, `GpioPullDown`. The internal pull resistors are roughly 40 kΩ, so they are weak: use external resistors for I2C, 1-Wire and long wires.
- `GpioSpeed`: `Low`, `Medium`, `High`, `VeryHigh`. This sets slew rate, not "how fast you can toggle". Low is fine for buttons, LEDs and kHz bit-banging. Higher speeds only add ringing and EMI.
- `furi_hal_gpio_init()` **`furi_check`-crashes on the AltFunction modes**. Use `furi_hal_gpio_init_ex()` with a `GpioAltFn*` for those, though normally the peripheral HALs do it for you.
- Write the level *before* switching a pin to output (`write(pin,false); init(pin, OutputPushPull, …)`) so the pin doesn't glitch to the old ODR value.
- For timing, `furi_delay_us()` busy-waits. Writes are a single store, so bit-banging works up to a few MHz. Wrap µs-critical sequences in `FURI_CRITICAL_ENTER()/EXIT()` and keep them short, because they block the scheduler and other ISRs.
- **On exit, set every pin you touched back to `GpioModeAnalog`.** A pin left as an output keeps driving whatever is connected after your app quits: it can fight the next app or module, keep a load powered, or drain the battery. A floating digital input with its Schmitt trigger enabled also leaks current. The peripheral HALs (`furi_hal_serial_deinit`, `furi_hal_pwm_stop`, I2C/SPI release, `onewire_host_stop`) already return their pins to analog, so you only need to do this for pins you configured yourself.
- You can test from the CLI without an app: `gpio mode PA7 1` (1 = output), `gpio set PA7 1`, `gpio read PC3`.

## 5. Interrupts (EXTI)

```c
void furi_hal_gpio_add_int_callback(const GpioPin* gpio, GpioExtiCallback cb, void* ctx); // also enables
void furi_hal_gpio_enable_int_callback(const GpioPin* gpio);
void furi_hal_gpio_disable_int_callback(const GpioPin* gpio);
void furi_hal_gpio_remove_int_callback(const GpioPin* gpio);
typedef void (*GpioExtiCallback)(void* ctx);  // runs in ISR context
```

Order: `furi_hal_gpio_init(pin, GpioModeInterruptFall/Rise/RiseFall, pull, speed)`, then `add_int_callback`. On exit, `remove_int_callback`, then `init_simple(pin, GpioModeAnalog)`.

**EXTI line sharing is the big trap.** The STM32 has one EXTI line per pin *number*, and the firmware keeps one callback slot per line:

- `add_int_callback` does `furi_check(slot == NULL)`, so claiming a line that is already taken **crashes**.
- Setting a pin to an interrupt mode *re-routes* that line to your port before you ever add a callback. Doing this on **PA6 (pin 3), PB3 (pin 5), PC3 (pin 7) or PB6 (pin 13)** steals the line from the Down or OK button. Setting the pin back to analog then disables the line completely, so **that button stops raising interrupts until reboot**. The input service only reads buttons when an interrupt wakes it, so the key seems dead or only registers when another key is pressed. Never put those pins in an interrupt mode. Poll them instead (for example from a `FuriTimer`).
- **PA7 (pin 2)** shares line 7 with PB7, which the expansion service watches by default. Call `expansion_disable()` first and `expansion_enable()` after cleanup:

```c
Expansion* expansion = furi_record_open(RECORD_EXPANSION);
expansion_disable(expansion); // frees EXTI line 7 (PB7 = USART RX detect)
furi_hal_gpio_init(&gpio_ext_pa7, GpioModeInterruptFall, GpioPullUp, GpioSpeedLow);
furi_hal_gpio_add_int_callback(&gpio_ext_pa7, pa7_isr, furi_thread_get_current_id());
/* ... */
furi_hal_gpio_remove_int_callback(&gpio_ext_pa7);
furi_hal_gpio_init_simple(&gpio_ext_pa7, GpioModeAnalog);
expansion_enable(expansion); // re-arms PB7 detection per user settings
furi_record_close(RECORD_EXPANSION);
```

- Safe interrupt pins: **PA4 (4), PB2 (6)** (not while the app also uses NFC), **PC1 (15)**, **PC0 (16)** (not when the expansion listener is set to LPUART), and **PB14 (17)**.
- Callback rules: you are in an ISR. Don't log, `malloc`, take a mutex or call `furi_record_*`. Signal a thread with `furi_message_queue_put(q, &ev, 0)` (timeout **must** be 0), `furi_thread_flags_set()` or `furi_semaphore_release()`. Debounce mechanical switches in the thread (by edge timestamps, about 20–50 ms) because the HAL doesn't.

## 6. 5 V output (OTG)

Prefer the Power service, because it keeps the "requested" state in sync with the GPIO app's **"5V on GPIO"** toggle and any other users:

```c
Power* power = furi_record_open(RECORD_POWER);
bool was_on = power_is_otg_enabled(power);
if(!was_on) power_enable_otg(power, true);
furi_delay_ms(50); // let the rail and the module settle
/* ... talk to the module ... */
if(!was_on) power_enable_otg(power, false); // don't kill the user's "5V on GPIO"
furi_record_close(RECORD_POWER);
```

- `power_is_otg_enabled()` returns whether OTG is *requested*. The raw HAL calls `furi_hal_power_enable_otg()` (returns `bool` success), `furi_hal_power_disable_otg()` and `furi_hal_power_is_otg_enabled()` talk to the charger directly and bypass the service's bookkeeping. Use them only for a quick check of the real state, as Sub-GHz does.
- Ways the user or other software can switch the rail: GPIO app → "5V on GPIO", CLI `power 5v 1|0`, the Infrared app's GPIO settings, and an expansion module's CONTROL frame (§17). Built-in features turn it on temporarily, for example iButton reading and `example_thermo` while using pin 17. Restoring the previous state, as above, keeps you from fighting these.
- Nothing turns the rail off when your app exits, so a forgotten `true` drains the battery.

## 7. UART (FuriHalSerial)

| Id | Peripheral | TX | RX | Notes |
|---|---|---|---|---|
| `FuriHalSerialIdUsart` | USART1 | 13 (PB6) | 14 (PB7) | Default log and expansion port (§3) |
| `FuriHalSerialIdLpuart` | LPUART1 | 15 (PC1) | 16 (PC0) | Same pins as external I2C. Stop bits 1 or 2 only. |

Call sequence: `expansion_disable` → `furi_hal_serial_control_acquire(id)` (**returns NULL if busy**) → `furi_hal_serial_init(h, baud)` (8N1) → optional `furi_hal_serial_configure_framing(h, FuriHalSerialDataBits8, FuriHalSerialParityEven, FuriHalSerialStopBits1)` → `furi_hal_serial_async_rx_start(h, cb, ctx, report_errors)` → … → `async_rx_stop` → `furi_hal_serial_deinit` → `furi_hal_serial_control_release` → `expansion_enable`.

```c
typedef struct {
    FuriHalSerialHandle* serial;
    FuriStreamBuffer* rx_stream;
    FuriThreadId worker; // thread that drains rx_stream
} Uart;
#define UART_FLAG_RX (1 << 1)

static void uart_rx_cb(FuriHalSerialHandle* handle, FuriHalSerialRxEvent event, void* ctx) {
    Uart* uart = ctx; // ISR context
    if(event & FuriHalSerialRxEventData) {
        while(furi_hal_serial_async_rx_available(handle)) {
            uint8_t byte = furi_hal_serial_async_rx(handle);
            furi_stream_buffer_send(uart->rx_stream, &byte, 1, 0);
        }
        furi_thread_flags_set(uart->worker, UART_FLAG_RX);
    }
}

static bool uart_open(Uart* uart, FuriHalSerialId id, uint32_t baud) {
    Expansion* expansion = furi_record_open(RECORD_EXPANSION);
    expansion_disable(expansion); // BEFORE acquire (see expansion.h)
    furi_record_close(RECORD_EXPANSION);
    uart->serial = furi_hal_serial_control_acquire(id);
    if(!uart->serial) { // someone else holds it
        expansion_enable(furi_record_open(RECORD_EXPANSION));
        furi_record_close(RECORD_EXPANSION);
        return false;
    }
    uart->rx_stream = furi_stream_buffer_alloc(512, 1);
    uart->worker = furi_thread_get_current_id();
    furi_hal_serial_init(uart->serial, baud); // 8N1
    furi_hal_serial_async_rx_start(uart->serial, uart_rx_cb, uart, false);
    return true;
}

static void uart_close(Uart* uart) {
    furi_hal_serial_async_rx_stop(uart->serial);
    furi_hal_serial_deinit(uart->serial); // pins back to analog
    furi_hal_serial_control_release(uart->serial);
    furi_stream_buffer_free(uart->rx_stream);
    Expansion* expansion = furi_record_open(RECORD_EXPANSION);
    expansion_enable(expansion); // AFTER release: restores user setting
    furi_record_close(RECORD_EXPANSION);
}
// TX: furi_hal_serial_tx(h, buf, len) returns once bytes are queued;
//     call furi_hal_serial_tx_wait_complete(h) before deinit or a baud change.
```

- `furi_hal_serial_async_rx()`, `_async_rx_available()` and `furi_hal_serial_dma_rx()` `furi_check(FURI_IS_IRQ_MODE())`: they may **only** be called inside the callback.
- For high baud rates or bursts, use DMA RX instead of per-byte IRQs: `furi_hal_serial_dma_rx_start(h, cb, ctx, false)`, with a callback of type `void cb(FuriHalSerialHandle*, FuriHalSerialRxEvent, size_t data_len, void*)` that drains with `furi_hal_serial_dma_rx(h, buf, n)` on `Data|Idle` events (internal ring of 256 bytes). Stop with `furi_hal_serial_dma_rx_stop`.
- `furi_hal_serial_is_baud_rate_supported()` accepts 9600–4 000 000. Change speed on the fly with `furi_hal_serial_set_br(h, baud)`. `furi_hal_serial_control_is_busy(id)` checks without acquiring.
- Reference: `applications/debug/uart_echo/` (worker thread + stream buffer + error events) and `applications/main/gpio/usb_uart_bridge.c`.

## 8. I2C

External bus `furi_hal_i2c_handle_external`: I2C3, **SCL = PC0 (pin 16), SDA = PC1 (pin 15), fixed 100 kHz**, open-drain with **no internal pull-ups**. Fit 2.2–4.7 kΩ to pin 9 unless the breakout board already has them. The pins float between transactions.

```c
#define BME280_ADDR (0x76 << 1) // HAL wants the 7-bit address shifted left

furi_hal_i2c_acquire(&furi_hal_i2c_handle_external); // mutex; required before any transfer
for(uint8_t addr7 = 0x08; addr7 < 0x78; addr7++) {
    if(furi_hal_i2c_is_device_ready(&furi_hal_i2c_handle_external, addr7 << 1, 5)) {
        FURI_LOG_I("I2C", "found 0x%02X", addr7);
    }
}
uint8_t chip_id = 0;
furi_hal_i2c_read_reg_8(&furi_hal_i2c_handle_external, BME280_ADDR, 0xD0, &chip_id, 50);
furi_hal_i2c_write_reg_8(&furi_hal_i2c_handle_external, BME280_ADDR, 0xF4, 0x27, 50);
uint8_t cmd = 0xF7, raw[8];
furi_hal_i2c_trx(&furi_hal_i2c_handle_external, BME280_ADDR, &cmd, 1, raw, sizeof(raw), 50);
furi_hal_i2c_release(&furi_hal_i2c_handle_external);
```

- **Address gotcha:** every function passes the address straight into the STM32 SADD field, so pass **`addr7 << 1`**. A datasheet's 0x76 becomes 0xEC. Passing 0x76 talks to 0x3B.
- Timeouts are in **ms**. Every call returns `bool` (false on NACK or timeout). Calling a transfer without `acquire` hits `furi_check` and crashes.
- Helpers (all `(handle, addr, …, timeout)`): `furi_hal_i2c_tx`, `furi_hal_i2c_rx`, `furi_hal_i2c_trx` (write, then repeated-start read), `read_reg_8/16`, `write_reg_8/16` (16-bit values are **big-endian** on the wire), `read_mem`/`write_mem` (8-bit memory address), and `tx_ext`/`rx_ext` (10-bit addresses and manual START/RESTART/STOP via `FuriHalI2cBegin*`/`FuriHalI2cEnd*`).
- Hold the bus for one logical transaction, not for the app's lifetime. Momentum's GPIO app has a ready-made **I2C Scanner**.

## 9. SPI

App-usable handle: **`furi_hal_spi_bus_handle_external`** on bus R (SPI1). **MISO = PA6 (pin 3), MOSI = PA7 (pin 2), SCK = PB3 (pin 5), CS = PA4 (pin 4)**, mode 0, 2 MHz (`furi_hal_spi_preset_1edge_low_2m`). It is **not initialized at boot**.

```c
const FuriHalSpiBusHandle* spi = &furi_hal_spi_bus_handle_external;
furi_hal_spi_bus_handle_init(spi); // once: CS (PA4) -> output, high
uint8_t tx[4] = {0x9F, 0, 0, 0}, rx[4] = {0}; // e.g. SPI flash JEDEC ID
furi_hal_spi_acquire(spi); // locks bus R, CS goes LOW
bool ok = furi_hal_spi_bus_trx(spi, tx, rx, sizeof(tx), 100);
furi_hal_spi_release(spi); // CS HIGH, pins analog, bus unlocked
if(ok) FURI_LOG_I("SPI", "id %02X %02X %02X", rx[1], rx[2], rx[3]);
furi_hal_spi_bus_handle_deinit(spi); // on app exit
```

- **CS is automatic: one acquire/release pair is one CS-low frame.** For "send command, then read", call `furi_hal_spi_bus_tx()` and then `furi_hal_spi_bus_rx()` inside the same acquire. `furi_hal_spi_bus_trx_dma()` exists for large blocks. Transfers `furi_check` that you hold the bus.
- `acquire` blocks forever on the bus R mutex, which Sub-GHz and NFC also use. Release promptly.
- **Different CS pin, same settings** (as Momentum/Unleashed's IMU driver does):

```c
static FuriHalSpiBusHandle spi_cs_pc3; // non-const copy
memcpy(&spi_cs_pc3, &furi_hal_spi_bus_handle_external, sizeof(FuriHalSpiBusHandle));
spi_cs_pc3.cs = &gpio_ext_pc3;
furi_hal_spi_bus_handle_init(&spi_cs_pc3);
```

- **Different mode or speed:** define your own handle with your own `LL_SPI_InitTypeDef` and event callback, mirroring the firmware's `furi_hal_spi_bus_external_handle_event_callback`. The SPI1 kernel clock is 64 MHz, so `DIV8` gives 8 MHz.

```c
static const LL_SPI_InitTypeDef spi_mode3_8m = {
    .Mode = LL_SPI_MODE_MASTER, .TransferDirection = LL_SPI_FULL_DUPLEX,
    .DataWidth = LL_SPI_DATAWIDTH_8BIT, .ClockPolarity = LL_SPI_POLARITY_HIGH,
    .ClockPhase = LL_SPI_PHASE_2EDGE, .NSS = LL_SPI_NSS_SOFT, // mode 3
    .BaudRate = LL_SPI_BAUDRATEPRESCALER_DIV8, .BitOrder = LL_SPI_MSB_FIRST,
    .CRCCalculation = LL_SPI_CRCCALCULATION_DISABLE, .CRCPoly = 7,
};
static void my_spi_event(const FuriHalSpiBusHandle* h, FuriHalSpiBusHandleEvent event) {
    if(event == FuriHalSpiBusHandleEventInit) {
        furi_hal_gpio_write(h->cs, true);
        furi_hal_gpio_init(h->cs, GpioModeOutputPushPull, GpioPullNo, GpioSpeedVeryHigh);
    } else if(event == FuriHalSpiBusHandleEventDeinit) {
        furi_hal_gpio_write(h->cs, true);
        furi_hal_gpio_init(h->cs, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
    } else if(event == FuriHalSpiBusHandleEventActivate) {
        LL_SPI_Init(h->bus->spi, (LL_SPI_InitTypeDef*)&spi_mode3_8m);
        LL_SPI_SetRxFIFOThreshold(h->bus->spi, LL_SPI_RX_FIFO_TH_QUARTER);
        LL_SPI_Enable(h->bus->spi);
        furi_hal_gpio_init_ex(h->miso, GpioModeAltFunctionPushPull, GpioPullNo, GpioSpeedVeryHigh, GpioAltFn5SPI1);
        furi_hal_gpio_init_ex(h->mosi, GpioModeAltFunctionPushPull, GpioPullNo, GpioSpeedVeryHigh, GpioAltFn5SPI1);
        furi_hal_gpio_init_ex(h->sck, GpioModeAltFunctionPushPull, GpioPullNo, GpioSpeedVeryHigh, GpioAltFn5SPI1);
        furi_hal_gpio_write(h->cs, false);
    } else if(event == FuriHalSpiBusHandleEventDeactivate) {
        furi_hal_gpio_write(h->cs, true);
        furi_hal_gpio_init(h->miso, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
        furi_hal_gpio_init(h->mosi, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
        furi_hal_gpio_init(h->sck, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
        LL_SPI_Disable(h->bus->spi);
    }
}
static const FuriHalSpiBusHandle my_spi = {
    .bus = &furi_hal_spi_bus_r, .callback = my_spi_event,
    .miso = &gpio_ext_pa6, .mosi = &gpio_ext_pa7, .sck = &gpio_ext_pb3, .cs = &gpio_ext_pc3,
};
```

Other presets: `furi_hal_spi_preset_1edge_low_{2m,4m,8m,16m}` (mode 0) and `_2edge_low_8m` (mode 1).

## 10. ADC

```c
furi_hal_gpio_init(&gpio_ext_pc3, GpioModeAnalog, GpioPullNo, GpioSpeedLow);
FuriHalAdcHandle* adc = furi_hal_adc_acquire(); // blocks until free
furi_hal_adc_configure(adc); // 2.048 V full scale, 64x oversampling
uint16_t raw = furi_hal_adc_read(adc, FuriHalAdcChannel4); // PC3 = channel 4
float mv = furi_hal_adc_convert_to_voltage(adc, raw);
furi_hal_adc_release(adc);
FURI_LOG_I("ADC", "%.1f mV", (double)mv); // explicit cast: -Wdouble-promotion is an error
```

- ADC pins and channels: pin 2 = ch12, pin 3 = ch11, pin 4 = ch9, pin 7 = ch4, pin 15 = ch2, pin 16 = ch1. Or use `gpio_pins[i].channel`, where `FuriHalAdcChannelNone` means no ADC.
- **Full scale is 2.048 V** by default (the internal reference). The other choice is `FuriHalAdcScale2500` via `furi_hal_adc_configure_ex(adc, scale, clock, oversample, sampling_time)`. Anything above that clips, so divide 3.3 V or 5 V signals down. Keep source impedance under 10 kΩ. Expect about 10 effective bits, and one default read takes about 260 µs.
- Internal channels: `FuriHalAdcChannelVREFINT`, `FuriHalAdcChannelTEMPSENSOR` and `FuriHalAdcChannelVBAT`, with `furi_hal_adc_convert_vref`, `_temp` and `_vbat`.
- `acquire` takes a mutex and blocks sleep (insomnia), so release between measurement bursts. Reference: `applications/examples/example_adc/`.

## 11. PWM

Only two outputs exist: **`FuriHalPwmOutputIdTim1PA7` (pin 2)** and **`FuriHalPwmOutputIdLptim2PA4` (pin 4)**.

```c
if(furi_hal_pwm_is_running(FuriHalPwmOutputIdTim1PA7)) return; // TIM1 busy -> don't start
furi_hal_pwm_start(FuriHalPwmOutputIdTim1PA7, 1000, 25); // 1 kHz, 25 %
furi_hal_pwm_set_params(FuriHalPwmOutputIdTim1PA7, 2000, 50); // change while running
furi_hal_pwm_stop(FuriHalPwmOutputIdTim1PA7); // pin -> analog, TIM1 clock off
```

- `duty` is an integer **percent** (`uint8_t`, 0–100) and `freq` is in Hz (`furi_assert(freq > 0)`). The counter clock is 64 MHz, so duty resolution gets coarse at high frequencies.
- **Calling `start` twice without `stop` crashes**, because enabling the timer bus twice hits a `furi_check`. Use `set_params` to change a running output. `FuriHalPwmOutputIdNone` or any other id makes `start`/`stop` crash. Below about 8 Hz, PA4 switches LPTIM2 to the 32.768 kHz LSE clock.

## 12. 1-Wire

`lib/one_wire/one_wire_host.h`, all functions exported:

```c
OneWireHost* ow = onewire_host_alloc(&gpio_ibutton); // pin 17 has a pull-up
onewire_host_start(ow); // pin -> open-drain, released high
FURI_CRITICAL_ENTER(); // bit timings are microsecond-critical
if(onewire_host_reset(ow)) { // true = presence pulse
    onewire_host_write(ow, 0xCC); // SKIP ROM
    onewire_host_write(ow, 0x44); // CONVERT T
}
FURI_CRITICAL_EXIT();
uint8_t rom[8];
onewire_host_reset_search(ow);
while(onewire_host_search(ow, rom, OneWireHostSearchModeNormal)) {
    if(maxim_crc8(rom, 7, MAXIM_CRC8_INIT) == rom[7]) FURI_LOG_I("1W", "fam %02X", rom[0]);
}
onewire_host_stop(ow); // pin -> analog
onewire_host_free(ow);
```

- Any header pin works, but **only pin 17 has a pull-up**. On other pins, add 4.7 kΩ to pin 9. `example_thermo` and the iButton reader both switch 5 V on (§6) while they run. The source doesn't say why, so mirror it when you use pin 17.
- Run whole transactions inside `FURI_CRITICAL_ENTER/EXIT`, as the example does, so the scheduler can't stretch slots. Never wait more than a few ms there: do the DS18B20's 750 ms conversion *outside* the critical section.
- Other functions: `read`, `read_bytes`, `write_bytes`, `read_bit`/`write_bit`, `target_search`, `set_overdrive`. There is also `onewire_slave_*` for emulating a device (it uses an EXTI callback on the pin, so §5 applies). Reference: `applications/examples/example_thermo/`.

## 13. Speaker

```c
if(furi_hal_speaker_acquire(1000)) { // mutex owned by THIS thread
    furi_hal_speaker_start(440.0f, 1.0f); // Hz, volume 0..1 (cubed internally)
    furi_delay_ms(200);
    furi_hal_speaker_stop();
    furi_hal_speaker_release();
}
```

- Ownership is per thread. `start`, `set_volume` and `stop` `furi_check(furi_hal_speaker_is_mine())`, so call them from the thread that acquired, or from an ISR, which skips the check. `acquire` itself crashes if called in an ISR.
- The direct HAL **ignores the user's volume setting**. The notification service only gets the speaker if it can acquire it within 30 ms, so while you hold it, system sounds are silently skipped. Acquire only around playback. For melodies, `applications/debug/speaker_debug/` uses the `music_worker` library (RTTTL).

## 14. LEDs, vibro, backlight (NotificationApp)

Use the notification service, not `furi_hal_light_set()` or `furi_hal_vibro_on()`. The service applies the user's LED brightness, vibro on/off and volume settings, layers your effect over the system's (charging LED and so on), and restores the previous state when your sequence ends. A raw `furi_hal_light_set` is overwritten at the next system notification, and it goes through the internal I2C bus, so it's unusable from ISRs.

```c
static const NotificationSequence seq_custom = {
    &message_red_255, &message_vibro_on, &message_note_c5, &message_delay_100,
    &message_vibro_off, &message_sound_off, &message_delay_50,
    &message_blue_255, &message_delay_250,
    NULL, // terminator is mandatory
};
NotificationApp* notif = furi_record_open(RECORD_NOTIFICATION);
notification_message(notif, &sequence_blink_blue_100); // async, queued
notification_message(notif, &sequence_success);
notification_message_block(notif, &seq_custom); // waits until played
notification_message(notif, &sequence_display_backlight_enforce_on);
notification_message(notif, &sequence_display_backlight_enforce_auto); // pair it!
furi_record_close(RECORD_NOTIFICATION);
```

- Stock sequences in `notification_messages.h`: blinks `sequence_blink_{red,green,blue,yellow,cyan,magenta,white}_100` (and `_10`); hardware blinking `sequence_blink_start_<color>`/`sequence_blink_stop`; feedback `sequence_success`, `_semi_success`, `_error`, `_single_vibro`, `_double_vibro`, `_audiovisual_alert`; display `sequence_display_backlight_on`/`_off`. Notes come from `notification_messages_notes.h` (`message_note_c5`, `message_note_a4`, …).
- **LEDs reset at the end of a sequence** unless it contains `&message_do_not_reset`. That's how `sequence_set_red_255` and `sequence_set_vibro_on` hold their state, and `sequence_reset_red`, `sequence_reset_rgb` and `sequence_reset_vibro` undo them. Always reset on exit.
- `sequence_display_backlight_enforce_on` increments a lock counter. Each one needs a matching `enforce_auto`, or the backlight stays on after your app quits.
- `message_force_speaker_volume_setting_1f` and `message_force_vibro_setting_on` override user settings for one sequence. Reserve them for alarms.

## 15. USB HID

```c
if(furi_hal_usb_is_locked()) return; // qFlipper/RPC session active
FuriHalUsbInterface* prev = furi_hal_usb_get_config();
furi_hal_usb_unlock();
if(!furi_hal_usb_set_config(&usb_hid, NULL)) return; // NULL = default VID/PID/strings
for(int i = 0; i < 50 && !furi_hal_hid_is_connected(); i++)
    furi_delay_ms(100); // host enumerates
for(const char* c = "Hi!"; *c; c++) {
    uint16_t key = HID_ASCII_TO_KEY(*c); // includes KEY_MOD_LEFT_SHIFT if needed (US layout)
    furi_hal_hid_kb_press(key);
    furi_hal_hid_kb_release(key);
    furi_delay_ms(10);
}
furi_hal_hid_kb_press(KEY_MOD_LEFT_GUI | HID_KEYBOARD_R); // Win+R
furi_hal_hid_kb_release_all();
furi_hal_usb_set_config(prev, NULL); // restore CDC (serial CLI)
```

- **Switching to HID removes the USB serial (CDC) port.** If you are driving the device over the CLI (`loader open …`), the port vanishes until the app restores `prev`, so plan to reconnect. Always restore on every exit path.
- `furi_hal_usb_is_locked()` is true while qFlipper or the mobile app holds an RPC session. The GPIO app then shows "Disconnect from PC or phone"; do the same rather than force-unlocking. (`applications/debug/usb_mouse/` unlocks unconditionally, which is fine for a debug tool.)
- Keycodes are `uint16_t` with modifiers in the high byte (`KEY_MOD_LEFT_CTRL` = `1<<8`, …), and up to 6 keys can be held at once. There are also mouse functions (`furi_hal_hid_mouse_move(dx,dy)`, `_press/_release(HID_MOUSE_BTN_LEFT)`, `_scroll`), consumer keys (`furi_hal_hid_consumer_key_press`), and `furi_hal_hid_get_led_state()` (Caps Lock and similar). `set_config` returns once the switch has *started*, so wait for `furi_hal_hid_is_connected()`.
- Custom identity: pass a `FuriHalUsbHidConfig {vid, pid, manuf[], product[]}` as `ctx` instead of NULL. Other interfaces: `usb_cdc_single`, `usb_cdc_dual`, `usb_hid_u2f`.

## 16. BLE extra beacon

A non-connectable advertiser that runs alongside the normal Bluetooth stack (`furi_hal_bt.h` + `extra_beacon.h`):

```c
GapExtraBeaconConfig cfg = {
    .min_adv_interval_ms = 100, .max_adv_interval_ms = 150,
    .adv_channel_map = GapAdvChannelMapAll, .adv_power_level = GapAdvPowerLevel_0dBm,
    .address_type = GapAddressTypeRandom, .address = {0xC0, 0x11, 0x22, 0x33, 0x44, 0x55},
};
uint8_t adv[] = {0x02, 0x01, 0x06, 0x05, 0xFF, 0xFF, 0xFF, 0x01, 0x02}; // flags + mfr data
if(furi_hal_bt_extra_beacon_is_active()) furi_hal_bt_extra_beacon_stop();
furi_check(furi_hal_bt_extra_beacon_set_config(&cfg)); // must be stopped
furi_check(furi_hal_bt_extra_beacon_set_data(adv, sizeof(adv))); // <= 31 bytes
furi_hal_bt_extra_beacon_start();
/* ... */
furi_hal_bt_extra_beacon_stop(); // otherwise it keeps advertising after exit
```

`set_config` needs the beacon stopped. Data is raw AD structures, at most `EXTRA_BEACON_MAX_DATA_SIZE` (31) bytes. The beacon **outlives your app**: `examples/example_ble_beacon/` deliberately leaves it running and reads it back with `furi_hal_bt_extra_beacon_get_config()`/`_get_data()`.

## 17. Expansion modules and the Wi-Fi devboard

**Expansion Module Protocol** (`documentation/ExpansionModules.md`) lets a module plugged into the header drive Flipper over RPC.

- **Wiring and connection:** USART on pins 13/14 or LPUART on 15/16, chosen in Settings → Expansion Modules → Listen UART (USART by default). The module pulls RX low → Flipper sends HEARTBEAT → the module must send a BAUD RATE frame within 250 ms (the link always starts at 9600) → STATUS → switch speed and wait 25 ms → CONTROL "Start RPC" → DATA frames (up to 64 bytes each, every frame answered with STATUS). HEARTBEATs at intervals under 250 ms keep an idle link up.
- **Frames:** `[type][payload][XOR checksum]`. Types: 0x01 heartbeat, 0x02 status, 0x03 baud, 0x04 control, 0x05 data. CONTROL commands: 0x00/0x01 start/stop RPC, **0x02/0x03 enable/disable 5 V OTG**.
- **App side:** your only duty is `expansion_disable()`/`expansion_enable()` around your own use of that UART (§7) or EXTI line 7 (§5). Testing tool: `applications/debug/expansion_test/`.

**Wi-Fi Devboard** (official, ESP32-S2) is a debug probe: Black Magic Probe (Wi-Fi or USB) or DAPLink (USB only), talking to Flipper over **SWD on pins 10/12**, and it forwards Flipper's UART log at 230400 baud. Turn on Settings → System → Debug and plug it in with Flipper **powered off**. More in `documentation/devboard/`. It is not a Wi-Fi API for apps: talking to custom ESP32 firmware is plain UART work (§7).

## 18. Complete example: blink an LED, read a button

Wiring: pin 2 (PA7) → 330 Ω → LED → GND (pin 8), and pin 6 (PB2) → push button → GND (pin 11). It compiles on the official, Momentum and Unleashed SDKs; it has not been run on hardware. The manifest needs `requires=["gui"]`.

```c
#include <furi.h>
#include <furi_hal.h>
#include <gui/gui.h>

#define LED_PIN     (&gpio_ext_pa7) // pin 2 -> 330R -> LED -> GND (pin 8)
#define BUTTON_PIN  (&gpio_ext_pb2) // pin 6 -> push button -> GND (pin 11)
#define DEBOUNCE_MS 30

typedef enum { EvInput, EvButton } EvType;
typedef struct {
    EvType type;
    InputEvent input;
} Ev;
typedef struct {
    FuriMessageQueue* queue;
    volatile bool led_on;
    bool button_down;
    uint32_t presses, last_edge;
} App;

static void button_isr(void* ctx) { // interrupt context: no logs, no malloc, no waits
    App* app = ctx;
    Ev ev = {.type = EvButton};
    furi_message_queue_put(app->queue, &ev, 0);
}
static void blink_timer_cb(void* ctx) { // timer service thread
    App* app = ctx;
    app->led_on = !app->led_on;
    furi_hal_gpio_write(LED_PIN, app->led_on); // BSRR write: atomic, thread-safe
}
static void input_cb(InputEvent* input, void* ctx) {
    App* app = ctx;
    Ev ev = {.type = EvInput, .input = *input};
    furi_message_queue_put(app->queue, &ev, FuriWaitForever);
}
static void draw_cb(Canvas* canvas, void* ctx) {
    App* app = ctx;
    char buf[40];
    snprintf(buf, sizeof(buf), "Btn %s, presses: %lu", app->button_down ? "DOWN" : "up", app->presses);
    canvas_draw_str(canvas, 2, 30, buf);
    canvas_draw_str(canvas, 2, 60, "Back: exit");
}

int32_t gpio_blink_app(void* p) {
    UNUSED(p);
    App* app = malloc(sizeof(App));
    *app = (App){.queue = furi_message_queue_alloc(16, sizeof(Ev))};

    furi_hal_gpio_write(LED_PIN, false); // set level first, then make it an output
    furi_hal_gpio_init(LED_PIN, GpioModeOutputPushPull, GpioPullNo, GpioSpeedLow);
    // PB2 = EXTI line 2: free unless NFC is running. Do NOT use PA6/PB3/PC3 here.
    furi_hal_gpio_init(BUTTON_PIN, GpioModeInterruptRiseFall, GpioPullUp, GpioSpeedLow);
    furi_hal_gpio_add_int_callback(BUTTON_PIN, button_isr, app);
    app->button_down = !furi_hal_gpio_read(BUTTON_PIN); // active low

    ViewPort* vp = view_port_alloc();
    view_port_draw_callback_set(vp, draw_cb, app);
    view_port_input_callback_set(vp, input_cb, app);
    Gui* gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(gui, vp, GuiLayerFullscreen);

    FuriTimer* timer = furi_timer_alloc(blink_timer_cb, FuriTimerTypePeriodic, app);
    furi_timer_start(timer, furi_ms_to_ticks(500));

    for(bool run = true; run;) {
        Ev ev;
        if(furi_message_queue_get(app->queue, &ev, FuriWaitForever) != FuriStatusOk) continue;
        if(ev.type == EvInput) {
            if(ev.input.type == InputTypeShort && ev.input.key == InputKeyBack) run = false;
        } else { // EvButton: debounce in thread context
            uint32_t now = furi_get_tick();
            if(now - app->last_edge < furi_ms_to_ticks(DEBOUNCE_MS)) continue;
            app->last_edge = now;
            bool down = !furi_hal_gpio_read(BUTTON_PIN);
            if(down && !app->button_down) app->presses++;
            app->button_down = down;
        }
        view_port_update(vp);
    }

    // Teardown: stop event sources first, then hand the pins back (analog = hi-Z, lowest power).
    furi_timer_free(timer); // stops and waits for a running callback
    furi_hal_gpio_remove_int_callback(BUTTON_PIN);
    furi_hal_gpio_init_simple(BUTTON_PIN, GpioModeAnalog); // also disarms EXTI line 2
    furi_hal_gpio_write(LED_PIN, false);
    furi_hal_gpio_init_simple(LED_PIN, GpioModeAnalog);

    view_port_enabled_set(vp, false);
    gui_remove_view_port(gui, vp);
    view_port_free(vp);
    furi_record_close(RECORD_GUI);
    furi_message_queue_free(app->queue);
    free(app);
    return 0;
}
```

If the button has to be on pin 3, 5 or 7, drop the interrupt: configure `GpioModeInput` + `GpioPullUp` and poll it from the timer callback.

## 19. Variant notes (Momentum / Unleashed)

These were checked against each firmware's source and its `api_symbols.csv`. The pin map (`furi_hal_resources.c`) and the PWM, ADC, I2C, serial, SPI-transfer and speaker HAL sources are identical to official, apart from the two small Unleashed differences in the table. So the pinout, EXTI conflicts and every snippet above apply to all three firmwares. Using any variant-only symbol makes the `.fap` load only on that firmware.

| | Momentum (mntm-012, API 87.1) | Unleashed (unlshd-095, API 88.26) |
|---|---|---|
| SPI | Extra handle **`furi_hal_spi_bus_handle_external_extra`** (same pins, CS = PC3 / pin 7). `momentum_settings.spi_cc1101_handle` and `.spi_nrf24_handle` (`SpiDefault` = CS PA4, `SpiExtra` = CS PC3) record the user's module wiring (`#include <momentum/momentum.h>`). | Official handles only |
| UART | `momentum_settings.uart_esp_channel` and `.uart_nmea_channel` (`FuriHalSerialId`) record which UART the user's ESP32 / GPS is on. Honour them in Momentum-targeted apps. | – |
| Expansion | `expansion_is_connected(Expansion*)` | `expansion_is_connected()`, `expansion_settings_load/save()` |
| GPIO / serial HAL | identical | `furi_hal_gpio_init()` uses `furi_assert` (not `furi_check`) for AltFunction modes, so release builds don't crash, but the call is still wrong. There is also a bounds-check fix in `furi_hal_serial_control`. |
| Backlight | RGB backlight hardware mod: `lib/drivers/rgb_backlight.h` (`rgb_backlight_set_color(idx, &RgbColor)`, rainbow modes) | Different RGB mod API in `notification/notification_app.h` (`rgb_backlight_update(float)`, `rgb_backlight_set_led_static_color()`). Not compatible with Momentum's. |
| USB | `furi_hal_usb_ccid.h` (virtual smartcard reader). HID keyboard descriptor only declares usages up to 101 (official: 255). | same as official |
| Other | GPIO app adds **I2C Scanner** and **I2C SFP** | `furi_hal_subghz_set_ext_leds_and_amp(bool)` for external CC1101 boards. `network_*`/`gps_*` services are proxied through the phone companion app, not hardware. |

The official **Video Game Module**'s IMU (ICM42688P) sits on the external SPI pins with CS = PC3 (pin 7) and INT = PB2 (pin 6), according to the `js_vgm` module in both variants. That combination is a real-world example of the CS-override pattern in §9.

## 20. Source pointers

All in the official firmware repo.

- HAL: `targets/f7/furi_hal/furi_hal_resources.{h,c}` (pin handles, `gpio_pins[]`, buttons), `furi_hal_gpio.c` (EXTI callback table), `furi_hal_serial_control.c` (UART, log and expansion arbitration), `furi_hal_i2c_config.c`, `furi_hal_spi_config.c`, `furi_hal_pwm.c`, `furi_hal_speaker.c`, and `targets/furi_hal_include/furi_hal_{adc,i2c,spi,usb,usb_hid,bt,power}.h`.
- Docs: `documentation/FuriHalBus.md` (which peripherals and timers the system owns), `ExpansionModules.md`, `devboard/`.
- Examples: `applications/examples/{example_adc,example_thermo,example_ble_beacon}/`, `applications/debug/{uart_echo,usb_mouse,speaker_debug,vibro_test,blink_test,expansion_test}/`, `applications/main/gpio/` (USB-UART bridge, 5 V toggle, expansion handling), `applications/services/notification/notification_messages.c`.
