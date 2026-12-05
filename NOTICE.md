# Third-party data

| Source | Used for | License |
|---|---|---|
| [ECDICT](https://github.com/skywind3000/ECDICT) | headword candidates, inflections (`exchange`), exam tags (`tag`) — **no definitions** | MIT |
| [wordfreq](https://github.com/rspeer/wordfreq) | frequency ranking | data: CC BY-SA 4.0 |
| [CMUdict](https://github.com/cmusphinx/cmudict) | US pronunciation, syllable stress | BSD-2-Clause |
| [OpenCC](https://github.com/BYVoid/OpenCC) | Simplified → Traditional character conversion (`s2tw`; Taiwan wording reviewed by model) | Apache-2.0 |
| [NGSL 1.2](https://www.newgeneralservicelist.com/new-general-service-list) and [NAWL 1.2](https://www.newgeneralservicelist.com/new-academic-word-list), by Charles Browne, Brent Culligan and Joseph Phillips | Membership tags, word lists and Anki decks. Matched official headwords against the core dictionary and reordered matches by dictionary frequency | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) |
| [Qwen3-TTS-12Hz-1.7B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base), by Qwen Team (Alibaba) | Optional US/UK offline pronunciation (53,639 clips: 21,084 core words + 5,643 A1–B2 phrases, locked US/UK studio narrator references) | Apache-2.0 |
| [Kokoro-82M v1.0](https://huggingface.co/hexgrad/Kokoro-82M), by Hexgrad and contributors | Optional IPA-driven audio pipeline (`scripts/build_audio.py`) | Apache-2.0 |

The official 1.2 inputs were [NGSL_12_stats.csv](https://www.newgeneralservicelist.com/s/NGSL_12_stats.csv)
and [NAWL_12_stats.csv](https://www.newgeneralservicelist.com/s/NAWL_12_stats.csv).

All definitions, English glosses, register labels, CEFR estimates, word families and affix analyses
are newly written and reviewed by large language models (primarily Claude models; proper-noun round-2 review includes Gemini 4 Neon; see each entry's `meta`).

# Licenses

- Data (`data/`, `work/merged/`, release files): Creative Commons Attribution-ShareAlike 4.0 International — see [LICENSE-DATA](LICENSE-DATA) / https://creativecommons.org/licenses/by-sa/4.0/
- Code (`scripts/`): MIT — see [LICENSE](LICENSE)
