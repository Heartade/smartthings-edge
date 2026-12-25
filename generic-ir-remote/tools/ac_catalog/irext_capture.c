/* Capture IRext (https://github.com/irext/core, MIT) AC frames for the catalog.
 * Writes the same row format as capture.cpp so generate.py's graph reducer and
 * verify.py can be reused. Dims: {mode 5, temp 23, fan 4, power 2, swingV 2,
 * swingH 2, previous power 2, 1, 1}. IRext has no horizontal-swing input, so
 * swingH repeats. Key choice per row:
 *   - target off, or turning on from off: Power key (a power command);
 *   - already on: Mode key, which carries the full state without toggling.
 * IRext clamps setpoints to 16-30 C; rows outside that repeat the clamped frame.
 * Carrier is fixed at 38 kHz (IRext does not model carrier frequency).
 * SPDX-License-Identifier: Apache-2.0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ir_decode.h"

static void u32(FILE *out, unsigned n) {
  unsigned char b[4] = {n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >> 24) & 255};
  fwrite(b, 1, 4, out);
}

int main(int argc, char **argv) {
  if (argc != 3) { fprintf(stderr, "usage: irext_capture remote.bin out.bin\n"); return 2; }
  FILE *in = fopen(argv[1], "rb");
  if (!in) { perror("open bin"); return 1; }
  static UINT8 bin[65536];
  size_t len = fread(bin, 1, sizeof(bin), in);
  fclose(in);
  if (ir_binary_open(REMOTE_CATEGORY_AC, SUB_CATEGORY_QUATERNARY, bin, (UINT16)len) != IR_DECODE_SUCCEEDED) {
    fprintf(stderr, "ir_binary_open failed: %s\n", argv[1]); return 1;
  }
  FILE *out = fopen(argv[2], "wb");
  if (!out) { perror("open out"); return 1; }
  /* Catalog order auto,cool,heat,dry,fan -> IRext enum values. */
  const int modes[5] = {AC_MODE_AUTO, AC_MODE_COOL, AC_MODE_HEAT, AC_MODE_DRY, AC_MODE_FAN};
  const int std_fan[4] = {0, 2, 3, 4}; /* stdAc fanspeed codes for auto/low/medium/high */
  u32(out, 5 * 23 * 4 * 2 * 2 * 2 * 2);
  static UINT16 data[USER_DATA_SIZE];
  for (int m = 0; m < 5; m++) for (int t = 10; t <= 32; t++) for (int f = 0; f < 4; f++)
  for (int p = 0; p < 2; p++) for (int sv = 0; sv < 2; sv++) for (int sh = 0; sh < 2; sh++)
  for (int pp = 0; pp < 2; pp++) {
    t_remote_ac_status s;
    memset(&s, 0, sizeof(s));
    int temp = t < 16 ? 16 : (t > 30 ? 30 : t);
    s.ac_power = p ? AC_POWER_ON : AC_POWER_OFF;
    s.ac_mode = (t_ac_mode)modes[m];
    s.ac_temp = (t_ac_temperature)(AC_TEMP_16 + temp - 16);
    s.ac_wind_speed = (t_ac_wind_speed)f;
    s.ac_wind_dir = sv ? AC_SWING_ON : AC_SWING_OFF;
    s.change_wind_direction = 0;
    memset(data, 0, sizeof(data));
    UINT8 key = (p && pp) ? KEY_AC_MODE_SWITCH : KEY_AC_POWER;
    UINT16 n = ir_decode(key, data, &s);
    for (unsigned i = 0; i < n; i++) {
      if (!data[i]) { fprintf(stderr, "zero duration in %s row m%d t%d f%d p%d\n", argv[1], m, t, f, p); return 1; }
    }
    unsigned count = n + (n % 2); /* pad a trailing mark with a 1 us space, as capture.cpp does */
    u32(out, 38000); u32(out, count);
    u32(out, m + 1); u32(out, temp); u32(out, std_fan[f]); u32(out, n ? 1 : 0);
    for (unsigned i = 0; i < count; i++) u32(out, i < n ? data[i] : 1);
  }
  fclose(out);
  ir_close();
  return 0;
}
