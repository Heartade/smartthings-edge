/* Capture IRext (https://github.com/irext/core, MIT) AC frames for the catalog.
 * Writes the same row format as capture.cpp so generate.py's graph reducer and
 * verify.py can be reused. Dims: {mode 5, temp 23, fan 4, power 2, swingV 2,
 * swingH 2, previous power 2, 1, 1}. IRext has no horizontal-swing input, so
 * swingH repeats. Key choice per row:
 *   - target off, or turning on from off: Power key (a power command);
 *   - already on: Mode key, which carries the full state without toggling.
 * Requests are normalized to what the remote file allows before encoding, and
 * the normalized temperature/fan is written to the row header (as capture.cpp
 * does with IRac::toCommon), so the hub reports what was actually sent:
 *   - setpoints clamp to the mode's IRext range (16-30 C at most); modes that
 *     ignore temperature keep the requested value;
 *   - a fan speed the mode does not allow becomes the nearest allowed speed
 *     (preferring faster); modes that ignore fan speed report auto;
 *   - modes missing from IRext's supported-mode mask produce no power-on frame;
 *     power-off rows in such modes send the off frame of a supported mode.
 * Carrier is fixed at 38 kHz (IRext does not model carrier frequency).
 * An optional third argument receives IRext's own capability report as JSON:
 * supported-mode mask, and per IRext mode the temperature range (-1 = the mode
 * ignores temperature) and wind-speed mask (0 = the mode ignores fan speed).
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
  if (argc != 3 && argc != 4) { fprintf(stderr, "usage: irext_capture remote.bin out.bin [info.json]\n"); return 2; }
  FILE *in = fopen(argv[1], "rb");
  if (!in) { perror("open bin"); return 1; }
  static UINT8 bin[65536];
  size_t len = fread(bin, 1, sizeof(bin), in);
  int truncated = !feof(in);
  fclose(in);
  if (truncated || len >= 65536) { fprintf(stderr, "remote binary too large: %s\n", argv[1]); return 1; }
  if (ir_binary_open(REMOTE_CATEGORY_AC, SUB_CATEGORY_QUATERNARY, bin, (UINT16)len) != IR_DECODE_SUCCEEDED) {
    fprintf(stderr, "ir_binary_open failed: %s\n", argv[1]); return 1;
  }
  if (argc == 4) {
    FILE *info = fopen(argv[3], "w");
    if (!info) { perror("open info"); return 1; }
    UINT8 mask = 0;
    get_supported_mode(&mask);
    fprintf(info, "{\"mode_mask\": %u, \"modes\": [", mask);
    for (int m = 0; m < AC_MODE_MAX; m++) {
      INT8 lo = -1, hi = -1; UINT8 speeds = 0;
      get_temperature_range((UINT8)m, &lo, &hi);
      get_supported_wind_speed((UINT8)m, &speeds);
      fprintf(info, "%s{\"temp_min\": %d, \"temp_max\": %d, \"speed_mask\": %u}",
              m ? ", " : "", lo < 0 ? -1 : lo + 16, hi < 0 ? -1 : hi + 16, speeds);
    }
    fprintf(info, "]}\n");
    fclose(info);
  }
  FILE *out = fopen(argv[2], "wb");
  if (!out) { perror("open out"); return 1; }
  /* Catalog order auto,cool,heat,dry,fan -> IRext enum values. */
  const int modes[5] = {AC_MODE_AUTO, AC_MODE_COOL, AC_MODE_HEAT, AC_MODE_DRY, AC_MODE_FAN};
  const int std_fan[4] = {0, 2, 3, 4}; /* stdAc fanspeed codes for auto/low/medium/high */
  UINT8 mode_mask = 0;
  get_supported_mode(&mode_mask);
  INT8 tmin[AC_MODE_MAX], tmax[AC_MODE_MAX];
  UINT8 speeds[AC_MODE_MAX];
  for (int i = 0; i < AC_MODE_MAX; i++) {
    tmin[i] = tmax[i] = -1; speeds[i] = 0;
    get_temperature_range((UINT8)i, &tmin[i], &tmax[i]);
    get_supported_wind_speed((UINT8)i, &speeds[i]);
  }
  u32(out, 5 * 23 * 4 * 2 * 2 * 2 * 2);
  static UINT16 data[USER_DATA_SIZE];
  for (int m = 0; m < 5; m++) for (int t = 10; t <= 32; t++) for (int f = 0; f < 4; f++)
  for (int p = 0; p < 2; p++) for (int sv = 0; sv < 2; sv++) for (int sh = 0; sh < 2; sh++)
  for (int pp = 0; pp < 2; pp++) {
    t_remote_ac_status s;
    memset(&s, 0, sizeof(s));
    int im = modes[m];
    if (!p && !(mode_mask & (1 << im))) {
      /* Power off must work from any UI mode: use the first supported mode. */
      for (int k = 0; k < 5; k++) if (mode_mask & (1 << modes[k])) { im = modes[k]; break; }
    }
    int temp = t < 16 ? 16 : (t > 30 ? 30 : t);
    int report_temp = temp;
    if (tmin[im] >= 0) {
      if (temp < tmin[im] + 16) temp = tmin[im] + 16;
      if (temp > tmax[im] + 16) temp = tmax[im] + 16;
      report_temp = temp;
    }
    int fan = f;
    if (speeds[im] == 0) fan = 0; /* the mode ignores fan speed */
    else if (!(speeds[im] & (1 << f))) {
      fan = -1;
      for (int d = 1; d < 4 && fan < 0; d++) {
        if (f + d < 4 && (speeds[im] & (1 << (f + d)))) fan = f + d;
        else if (f - d >= 0 && (speeds[im] & (1 << (f - d)))) fan = f - d;
      }
      if (fan < 0) fan = 0;
    }
    s.ac_power = p ? AC_POWER_ON : AC_POWER_OFF;
    s.ac_mode = (t_ac_mode)im;
    s.ac_temp = (t_ac_temperature)(AC_TEMP_16 + temp - 16);
    s.ac_wind_speed = (t_ac_wind_speed)fan;
    s.ac_wind_dir = sv ? AC_SWING_ON : AC_SWING_OFF;
    s.change_wind_direction = 0;
    memset(data, 0, sizeof(data));
    UINT8 key = (p && pp) ? KEY_AC_MODE_SWITCH : KEY_AC_POWER;
    UINT16 n = (mode_mask & (1 << im)) ? ir_decode(key, data, &s) : 0;
    for (unsigned i = 0; i < n; i++) {
      if (!data[i]) { fprintf(stderr, "zero duration in %s row m%d t%d f%d p%d\n", argv[1], m, t, f, p); return 1; }
    }
    unsigned count = n + (n % 2); /* pad a trailing mark with a 1 us space, as capture.cpp does */
    u32(out, 38000); u32(out, count);
    u32(out, m + 1); u32(out, report_temp); u32(out, std_fan[fan]); u32(out, n ? 1 : 0);
    for (unsigned i = 0; i < count; i++) u32(out, i < n ? data[i] : 1);
  }
  fclose(out);
  ir_close();
  return 0;
}
