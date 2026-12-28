// SPDX-License-Identifier: MIT
#include "input.h"
namespace rh {
void Button::begin(bool pressed,uint32_t now) {
  raw=stable=pressed; armed=!pressed; sent=false; changed=downSince=now;
}
int Button::poll(bool pressed,uint32_t now,uint32_t holdMs) {
  if(pressed!=raw) { raw=pressed; changed=now; }
  if(raw!=stable && now-changed>=25) {
    stable=raw;
    if(stable) { downSince=changed; sent=false; }
    else if(!armed) armed=true;
    else if(!sent) return changed-downSince>=holdMs?2:1;
  }
  if(armed && stable && raw && !sent && now-downSince>=holdMs) { sent=true; return 2; }
  return 0;
}
}
