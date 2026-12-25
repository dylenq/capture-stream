# Golden wire fixtures

These two files are the bytes of wire format v1. Never edit them to make a test pass; if a
test fails against them, the code drifted from the published format.

Three suites read them: Swift `WireTests` (client parser), and Python `test_wire_golden`
(server packer and `tools/probe.py`).

## video_packet.bin (24 bytes, struct `!2sBBIHHQ` + payload)

| Field | Offset | Width | Value |
|-------|--------|-------|-------|
| magic | 0 | 2 | "CV" (43 56) |
| version | 2 | 1 | 1 |
| flags | 3 | 1 | 0 |
| frame ID | 4 | 4 | 0x01020304 |
| slice index | 8 | 2 | 0x0105 |
| slice count | 10 | 2 | 0x0209 |
| capture micros | 12 | 8 | 0x1112131415161718 |
| payload | 20 | 4 | ff d8 ff d9 |

## audio_packet.bin (24 bytes, struct `!2sBBIQ` + payload)

| Field | Offset | Width | Value |
|-------|--------|-------|-------|
| magic | 0 | 2 | "CA" (43 41) |
| version | 2 | 1 | 1 |
| flags | 3 | 1 | 0 |
| sequence | 4 | 4 | 0x0A0B0C0D |
| capture micros | 8 | 8 | 0x2122232425262728 |
| payload | 16 | 8 | a0 a1 a2 a3 a4 a5 a6 a7 |
