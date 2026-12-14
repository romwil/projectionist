"""Probe details for the owner's Media info panel."""

import unittest

from projectionist.engine.probe import parse_ffprobe


class ProbeDetailTests(unittest.TestCase):
    def test_frame_rate_chroma_coded_size_and_sample_rate(self) -> None:
        probe = parse_ffprobe(
            {
                "format": {
                    "format_name": "matroska,webm",
                    "duration": "5459.0",
                    "bit_rate": "34052000",
                    "size": "1",
                },
                "streams": [
                    {
                        "index": 0,
                        "codec_type": "video",
                        "codec_name": "h264",
                        "width": 1920,
                        "height": 1080,
                        "coded_width": 1920,
                        "coded_height": 1088,
                        "avg_frame_rate": "24000/1001",
                        "pix_fmt": "yuv420p",
                        "profile": "High",
                        "level": 41,
                    },
                    {
                        "index": 1,
                        "codec_type": "audio",
                        "codec_name": "pcm_s24le",
                        "channels": 1,
                        "sample_rate": "48000",
                        "tags": {"language": "eng"},
                    },
                ],
            }
        )
        video, audio = probe.streams
        self.assertEqual(video.frame_rate, 23.976)
        self.assertEqual(video.chroma, "4:2:0")
        self.assertEqual((video.coded_width, video.coded_height), (1920, 1088))
        self.assertEqual(audio.sample_rate, 48000)
        self.assertEqual(audio.frame_rate, 0.0)


if __name__ == "__main__":
    unittest.main()
