// SPDX-License-Identifier: MIT
#include "logic.h"
#include <cassert>
#include <cstring>
#include <string>

Frame send(LineReader& reader, const std::string& text) {
  Frame frame;
  for (char c : text) frame = reader.feed(c);
  return frame;
}

int main() {
  Encoder knob;
  knob.begin(3);
  assert(knob.edge(1) == 0);
  assert(knob.edge(0) == 1); // Clockwise: 11 -> 01 -> 00
  assert(knob.edge(1) == 0);
  assert(knob.edge(3) == -1);
  assert(knob.edge(1) == 0 && knob.edge(3) == 0); // Contact bounce
  assert(knob.edge(0) == 0); // Both bits changed, no valid step

  Button key;
  assert(!key.pressed(true, 100));
  assert(!key.pressed(false, 101));
  assert(!key.pressed(true, 102));
  assert(key.pressed(true, 127));
  assert(!key.pressed(true, 160));

  LineReader reader;
  assert(!strcmp(kHello, "HELLO rackhud-panel 1 0.1.0 starter"));
  assert(send(reader, "{\"t\":\"hello\"}\r\n").type == Frame::Hello);
  assert(send(reader, "{\"t\":\"hello\"}").type == Frame::None);
  assert(reader.feed('\n').type == Frame::Hello);
  const std::string lab = "{\"t\":\"lab\",\"sum\":[3,5,7,8,1],\"h\":[],\"a\":[]}";
  Frame frame = send(reader, lab + "\n");
  assert(frame.type == Frame::Lab && frame.up == 3 && frame.total == 5);
  assert(send(reader, lab + std::string(6143 - lab.size(), ' ') + "\n").type == Frame::Lab);
  assert(send(reader, lab + std::string(6144 - lab.size(), ' ') + "\n").type == Frame::None);
  assert(send(reader, "{\"t\":\"lab\",\"sum\":[6,5]}\n").type == Frame::None);
  assert(send(reader, "{\"t\":\"lab\",\"sum\":[\"3\",5]}\n").type == Frame::None);
  assert(send(reader, "{\"t\":\"lab\"\n").type == Frame::None);
  assert(send(reader, "{\"t\":\"err\"}\n").type == Frame::Error);
  assert(send(reader, "{\"t\":\"hello\"}\n").type == Frame::Hello);
}
