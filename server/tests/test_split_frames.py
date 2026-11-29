from loader import StrictTestCase, load_module

srv = load_module("capture_streamd", "server/capture-streamd.py")
S = b"\xff\xd8\xff"
E = b"\xff\xd9"


def split(data):
    buf = bytearray(data)
    return srv.split_frames(buf), bytes(buf)


class SplitFramesTest(StrictTestCase):
    def test_one_frame(self):
        self.assertEqual(split(S + b"AB" + E), ([S + b"AB" + E], b""))

    def test_trailing_bytes_kept(self):
        self.assertEqual(split(S + b"AB" + E + b"xx"), ([S + b"AB" + E], b"xx"))

    def test_two_back_to_back(self):
        f1, f2 = S + b"A" + E, S + b"B" + E
        self.assertEqual(split(f1 + f2), ([f1, f2], b""))

    def test_missing_eoi_ends_at_next_soi(self):
        self.assertEqual(split(S + b"A" + S + b"B"), ([S + b"A"], S + b"B"))

    def test_eoi_after_next_soi(self):
        self.assertEqual(split(S + b"A" + S + b"B" + E), ([S + b"A", S + b"B" + E], b""))

    def test_leading_garbage_dropped(self):
        self.assertEqual(split(b"zz" + S + b"A" + E), ([S + b"A" + E], b""))

    def test_garbage_between_frames_dropped(self):
        f1, f2 = S + b"A" + E, S + b"B" + E
        self.assertEqual(split(f1 + b"junk" + f2), ([f1, f2], b""))

    def test_no_soi_keeps_last_two_bytes(self):
        self.assertEqual(split(b"abcdef"), ([], b"ef"))

    def test_single_byte_kept(self):
        self.assertEqual(split(b"a"), ([], b"a"))

    def test_partial_soi_at_end_kept(self):
        self.assertEqual(split(b"abc\xff\xd8"), ([], b"\xff\xd8"))

    def test_unfinished_frame_kept_whole(self):
        self.assertEqual(split(S + b"AB"), ([], S + b"AB"))

    def test_split_across_reads(self):
        buf = bytearray(S + b"A")
        self.assertEqual(srv.split_frames(buf), [])
        self.assertEqual(bytes(buf), S + b"A")
        buf += b"B" + E
        self.assertEqual(srv.split_frames(buf), [S + b"AB" + E])
        self.assertEqual(bytes(buf), b"")

    def test_mutates_in_place(self):
        buf = bytearray(S + b"A" + E + b"xx")
        same = buf
        srv.split_frames(buf)
        self.assertIs(buf, same)
        self.assertEqual(bytes(buf), b"xx")

    def test_four_byte_soi_eoi_is_not_a_frame(self):
        # Quirk pinned as-is: EOI is searched from index 3, so ff d8 ff d9 is not a frame.
        self.assertEqual(split(S + b"\xd9"), ([], S + b"\xd9"))
