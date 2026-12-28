# Signals: SE ↔ MCU link, display bus, buttons

Levels, timing, framing and bytes on the Nano S+'s lines. Which SE ball, MCU pin and test pad
carries each signal is in [`secure_element.md`](secure_element.md) §3.2 and
[`kicad.md`](kicad.md); this file names signals only.

Besides the tags from the README (**[seen]**, **[inferred]**, **[TBD]**), this file uses
**[trace]**: recorded on the lines of a simulated device. The byte values and the order of
events are as recorded; timings are approximate. Nothing tagged **[trace]** has been confirmed
with a logic analyser on a real board yet.

```
  host <== USB ==> MCU <== CLK, I/O, RST ==> SE ==> OLED (SCLK, MOSI, CS#, D/C#, RES#)
                                              ^
                                              +---- buttons (left, right)
```

The screen and the buttons are wired to the SE only. **No display data and no button state
crosses the SE ↔ MCU link.**

## 1. SE ↔ MCU link (ISO 7816-3 style, three wires)

### 1.1 Electrical

| Line | Driven by | Idle | Notes |
|---|---|---|---|
| CLK | MCU | low until the clock starts | Continuous **12 MHz** square wave once started **[trace]** |
| I/O | both, half duplex | **high** | One wire for both directions |
| RST | MCU | **low = SE held in reset** | The SE runs while RST is high |

### 1.2 Power-up sequence **[trace]**

| t (ms) | Event |
|---|---|
| ~0.2 | CLK starts (12 MHz); RST still low |
| ~112 | RST goes high |
| ~114.7 | SE sends its ATR (about 30 000 clocks after RST rises, inside ISO 7816-3's 40 000-clock window) |
| ~137.5 | MCU sends a PPS. The SE echoes it, then both sides switch rate |
| ~239.8 | First packet from the SE (§1.4) |

### 1.3 Character format and rates

- **Frame:** ISO 7816-3 characters: start bit, 8 data bits LSB first (direct convention,
  TS = `3B`), even parity. Stop/guard time on the line and parity-error signalling (in either
  direction) are **[TBD]**.
- **Initial rate:** F = 372, D = 1 → **372 clocks per bit = 32 258 bit/s** at 12 MHz.
- **ATR** (measured with version `1.0.2`, [`secure_element.md`](secure_element.md) §3.3; **[trace]** with `1.6.0`):

  ```
  3B 1B 87 05 31 2E 36 2E 30 04 33 10 00 04
  TS T0 TA1 |-- 05 "1.6.0" ---| |-04 target_id 0x33100004-|
  ```
  `TA1 = 87`: Fi = 8 (reserved in ISO 7816-3), Di = 7 (D = 64). No TDi, so T=0 only and no TCK.
  The historical bytes are two length-prefixed fields: a version string, which differs between
  units (`1.0.2` on the measured one), and the target id.
- **PPS** (MCU → SE, then the SE echoes the same 4 bytes) **[trace]**:

  ```
  FF 10 97 78        PPSS, PPS0 (PPS1 follows, T=0), PPS1 = 0x97, PCK
  ```
  PPS1 `97` = Fi 9 (F = 512), Di 7 (D = 64), so F/D = **8 clocks per bit = 1.5 Mbit/s** at 12 MHz.
  It's not the `87` the ATR offers. Everything after the echo runs at this rate.
- After the PPS there is **no ISO 7816 T=0 layer** (no APDU headers, procedure bytes or
  GET RESPONSE). Both directions carry a raw byte stream of packets on the one wire.

### 1.4 Packets

Every exchange after the PPS is a packet (Ledger's SEPROXYHAL format, as named in its public SDK):

```
+-------+-----------------+--------------------+
|  tag  | length (u16 BE) | payload (length B) |
+-------+-----------------+--------------------+
```

e.g. `4E 00 02 00 64` = tag `0x4E`, 2 bytes of payload, `00 64`.

Turn taking (half duplex) **[trace]**:

1. The SE opens with `1F 00 01 01`. The MCU answers with **one** packet, the session start (`01`).
2. In its turn the SE sends any number of **commands** (tags `0x30`–`0x5F`), then **one status**
   (tags `0x60`–`0x6F`, normally `60 00 02 00 00`). The status ends its turn.
3. The MCU then sends **exactly one event** (tags `0x01`–`0x2F`), once it has one (a timer tick,
   a USB transfer…). Until then the line is quiet.
4. Back to 2.

### 1.5 Packets seen in a normal session **[trace]**

From power-on through USB enumeration and one APDU (`E0 01 00 00 00`):

| Tag | SDK name | Dir | Payload as seen | Content |
|---|---|---|---|---|
| `1F` | SE_READY_TO_RECEIVE_START_SESSION | SE→MCU | `01` | opens the session |
| `01` | SESSION_START_EVENT | MCU→SE | `00 18 00 03 01` `05 "4.7.0"` `04 f4 d8 aa 43` `06 "3.16.0"` `04 f1 30 89 74` | kind byte (`00`), a 32-bit word, then length-prefixed fields: MCU firmware version, a key id, MCU bootloader version, a key id |
| `4E` | SET_TICKER_INTERVAL | SE→MCU | `00 64` | tick period in ms, u16 BE (100 ms) |
| `0E` | TICKER_EVENT | MCU→SE | (none) | one tick per period (seen every ~104 ms) |
| `60` | GENERAL_STATUS | SE→MCU | `00 00` | ends the SE's turn |
| `33` | UNSEC_CHUNK_READ_EXT | SE→MCU | e.g. `00 20 02 00 00 4d 60`, `00 f0 02 00 00 00 f0` | asks the MCU for a chunk of its memory (32 or 240 bytes). Layout **[inferred]**: u16 length, u8 area, u32 offset |
| `12` | UNSEC_CHUNK_EVENT | MCU→SE | the bytes asked for | answer to `33` |
| `31` | MCU | SE→MCU | `01` | **[TBD]** |
| `52` | REQUEST_STATUS | SE→MCU | (none) | about once a second **[TBD]** |
| `4F` | USB_CONFIG | SE→MCU | §1.6 | USB device control |
| `0F` | USB_EVENT | MCU→SE | `01` | bus reset (the SDK also defines `02` SOF, `04` suspend, `08` resume) |
| `10` | USB_EP_XFER_EVENT | MCU→SE | `ep type len data…` | a USB transfer completed, §1.6 |
| `50` | USB_EP_PREPARE | SE→MCU | `ep dir len data…` | arm an endpoint or send data, §1.6 |

Volume: in the first second after the session start there are 144 chunk read/answer pairs. Then,
when idle, the line carries one tick every 100 ms, each answered with `60 00 02 00 00`. Tags the
SDK defines for BLE, NFC, battery, screen or buttons (`05`) never appear on this device.

### 1.6 USB over the link **[trace]**

The MCU is the USB full-speed device on the bus. Each SETUP and data packet from the host is
forwarded over the link, and the descriptors, endpoint configuration and replies all come from the
SE.

`USB_CONFIG` (`4F`), first payload byte:

| Byte 0 | Meaning | Seen |
|---|---|---|
| `01` | connect | `4F 00 01 01` |
| `02` | disconnect | `4F 00 01 02` |
| `03 aa` | set device address `aa` | `03 00` at start, `03 01` after SET_ADDRESS |
| `04 n {ep type mps}×n` | configure endpoints: address, type (`01` control, `02` interrupt, `03` bulk), max packet size | `04 01 00 01 40` (EP0 control, 64), `04 01 82 02 40`, `04 01 02 02 40` … |

At start the SE sends disconnect, address 0, connect: a soft re-enumeration.

- `USB_EP_XFER_EVENT` (`10`), MCU→SE: `ep, type, len, data…`. Type `01` = SETUP received,
  `02` = IN transfer done, `04` = OUT data received.
- `USB_EP_PREPARE` (`50`), SE→MCU: `ep, dir, len, data…`. Dir `10` = expect SETUP,
  `20` = IN (send these bytes), `30` = OUT (accept up to `len` bytes). The SDK also defines `40`
  stall and `80` unstall.

Enumeration:

```
MCU→SE 10  00 01 08  80 06 00 01 00 00 08 00          SETUP GET_DESCRIPTOR(device, 8)
SE→MCU 50  00 20 08  12 01 10 02 00 00 00 40          IN: first 8 bytes of the device descriptor
MCU→SE 10  80 02 08                                   IN done
SE→MCU 50  00 30 00                                   OUT, zero length (status stage)
MCU→SE 10  00 01 08  00 05 01 00 00 00 00 00          SETUP SET_ADDRESS(1)
SE→MCU 4F  03 01 ; 50 00 20 00                        address 1, zero-length IN
   … GET_DESCRIPTOR device (18 B), configuration (9 B, then 0x60 B) …
MCU→SE 10  00 01 08  00 09 01 00 00 00 00 00          SETUP SET_CONFIGURATION(1)
SE→MCU 4F  04 01 82 02 40 ; 4F 04 01 02 02 40 ; 50 02 30 40     EP 0x82/0x02 interrupt, 64 B
       4F  04 01 83 02 40 ; 4F 04 01 03 02 40 ; 50 03 30 40     EP 0x83/0x03
       4F  04 01 81 02 40 ; 4F 04 01 01 02 40 ; 50 01 30 40     EP 0x81/0x01
```

Device descriptor: `12 01 10 02 00 00 00 40 97 2c 00 50 01 02 01 02 03 01`, so VID `0x2C97`,
PID `0x5000`, USB 2.1, EP0 64 bytes. The 0x60-byte configuration has three HID interfaces on the
three interrupt endpoint pairs.

An APDU travels in 64-byte HID reports on EP `0x02` (OUT) / `0x82` (IN), framed as channel
`01 01`, tag `05`, sequence u16 BE, and in the first report the APDU length u16 BE:

```
MCU→SE 10  82 04 40  01 01 05 00 00 00 05 e0 01 00 00 00 00…   OUT report: APDU E0 01 00 00 00
SE→MCU 50  02 30 40                                            re-arm OUT EP 0x02
SE→MCU 50  82 20 40  01 01 05 00 00 00 22 33 10 00 04 05 "1.6.0" … 90 00 00…   IN report, 0x22-byte response
SE→MCU 60  00 00                                               end of turn
```

The OUT report's `ep` byte reads `82` rather than `02`; why is **[TBD]**.

## 2. Display bus (SE → OLED, write-only 4-wire SPI)

### 2.1 Lines

| Signal | Idle | Notes |
|---|---|---|
| SCLK | **low** | |
| MOSI | last bit | |
| CS# | **high** | active low |
| D/C# | low | high = data, low = command |
| RES# | high | no reset pulse after power-up **[trace]** |

There's no MISO line: nothing is read back from the controller.

### 2.2 Byte format **[trace]**

SPI **mode 0**, **MSB first**. A 128-byte page takes about 0.55 ms (≈ 1.9 Mbit/s); the rate on a
real board and its regularity are **[TBD]**.

```
D/C#  ==X=========(command: low / data: high)==============================X== (back low)
CS#   ‾‾‾\________________________________________________________________/‾‾‾
SCLK  ________/‾\__/‾\__/‾\__/‾\__/‾\__/‾\__/‾\__/‾\_______________________
MOSI  ======X b7 X b6 X b5 X b4 X b3 X b2 X b1 X b0 X======================
```

D/C# is set before CS# falls. Each bit is set on MOSI while SCLK is low and latched on the rising
edge. After the 8th bit SCLK returns low, CS# rises and D/C# goes back low. **CS# frames every
byte**: it isn't held across a burst.

### 2.3 Panel set-up **[trace]**

The controller is an SSD1306-family 128×64 monochrome OLED. The set-up is sent 0.8 ms after the
MCU's session-start packet:

```
AE          display off
20 02       page addressing mode
00 10       column start 0
B0          page 0
81 40       contrast 0x40
C0          COM scan normal
A1          segment remap
A6          normal (not inverted)
A8 3F       multiplex 64
D3 00       display offset 0
D9 1F       pre-charge
DA 10       COM pins configuration
DB 40       VCOMH
8D 14       charge pump on
A4          display follows RAM
21 00 7F    column range 0..127
22 00 07    page range 0..7
```

Whether every unit gets this same sequence is **[TBD]**.

### 2.4 Frame updates **[trace]**

Each frame is:

```
CMD   [40] DB xx  D5 xx  81 xx  A6 C0 A1 B0      VCOMH, clock/oscillator, contrast,
                                                 normal, COM scan, remap, page 0
DATA  128 bytes                                  page 0, columns 0..127
CMD   B1          DATA 128 bytes                 page 1
 …
CMD   B7          DATA 128 bytes                 page 7
```

That's 8 × 128 = 1024 data bytes, one bit per pixel, each byte a vertical strip of 8 rows (LSB on
top). The first frame is followed by `AF` (display on). **The `DB`, `D5` and `81` values vary
from frame to frame**: `DB 40`→`DB 60`, `D5 60`→`D5 20`, `81 43`→`81 42` in the capture.

## 3. Buttons

| Button | Idle level | Pressed |
|---|---|---|
| Right | **high** | **low** |
| Left | **high** | **low** |

The buttons are active low: held high by pull-ups (where: **[TBD]**) and pulled to
GND when pressed **[inferred]**. They're plain levels read by the SE; nothing about them crosses
the SE ↔ MCU link, even while a button is pressed **[trace]** (unlike the Nano S, where the MCU
reads the buttons).

## 4. Open points

- Probe it all on a real board: CLK frequency, the RST-rise-to-ATR delay, the PPS, the display
  rate and per-byte CS# framing.
- Whether all units get the same display set-up.
- Whether the SE flags parity errors on I/O.
- The layout of `UNSEC_CHUNK_READ_EXT`; tag `31` with `01`; `REQUEST_STATUS`; the `82` in the OUT
  report's `ep` byte.
