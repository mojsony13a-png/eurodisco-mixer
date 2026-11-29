# eurodisco-mixer  
# 🎛 AI Eurodisco Mixer & EQ (Pro DSP)

A pure **NumPy / SciPy** multi-track 80s Eurodisco & Modern Talking-inspired stem generator with a **Gradio** web interface, **Guidance Scale (CFG) DSP**, **Master EQ**, and instant **Ableton Live Mouse Chord** export.

> **👋 Note from the Creator:**  
> I am a music producer, **not a programmer**. I built this tool with AI assistance because heavy neural audio models were either too slow on consumer GPUs or lacked clean, phase-locked multi-track separation for DAW workflows.  
> **Developers, audio DSP engineers, and synth enthusiasts: your Pull Requests, forks, and ideas are warmly welcome!**

---

## ✨ Why This Tool? (Key Features)

* **⚡ Zero-Latency Pure DSP (No Heavy Models):** Generates clean 44.1 kHz WAV stems in ~0.1 seconds using pure `NumPy` and `SciPy`—no 10 GB model downloads or VRAM bottlenecks.
* **🎚️ 6 Synchronized WAV Stems + Full Mix:** Outputs phase-locked individual tracks ready for mixing:
  1. `Kick`
  2. `Snare & Clap`
  3. `Hi-Hats`
  4. `Cowbell / Percussion`
  5. `Synth Bass` (80s octave bassline)
  6. `Synth Lead` (detuned 80s supersaw + bell overtones)
  7. `Full Master Mix`
* **🧠 Guidance Scale (CFG) & Musical Controls:**
  * **Guidance Scale (1.0 – 10.0):** Dynamically adjusts sidechain pumping depth, bass harmonic saturation, and 80s bell-synth overtones.
  * **Kick Punch / Warmth (0 – 100%):** Morphs between a warm, round 80s analog *LinnDrum*-style kick and a hard modern club punch.
  * **Melodic Variation (0 – 100%):** Adds call-and-response phrase variations and analog chorus detuning.
* **🎛️ Master Strip & EQ:** Built-in low (< 300 Hz) and high (> 4000 Hz) shelving EQ applied consistently across the master and exported stems.
* **🖱️ Direct Ableton Live Export (`Mouse Chord`):** On Windows, hold **Right Click + Left Click** anywhere to automatically load all 6 generated WAV stems into the clipboard (`CF_HDROP`) and paste (`Ctrl+V`) them straight onto Ableton Live tracks.

---

## 🚀 Quick Start

1. **Clone the repository:**
   ```bash
 
  
  git clone https://github.com/mojsony13a-png/eurodisco-mixer.git
  
  
  cd eurodisco-mixer
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   *(Optional on Windows for the Mouse Chord Ableton auto-paste feature: `pip install pywin32`)*

3. **Run the app:**
   ```bash
   python eurodisco_mixer.py
   ```
   Open the local interface in your browser at **`http://127.0.0.1:7860`**.

---

## 🛠 Roadmap & Ideas for Contributors (Help Wanted!)

If you would like to help improve this project, here are the most wanted features from a producer's perspective:

* [ ] **MIDI Export (`.mid`):** Export the generated chord progressions, octave basslines, and lead melodies as MIDI files alongside the WAV stems so producers can route them to hardware synths or VSTs (Sylenth1, Serum, Diva, etc.).
* [ ] **Authentic 80s Synth & Drum Engines:** Add FM bell leads, BBD stereo chorus/flanger effects, gated reverb algorithms, and classic LinnDrum / Simmons drum synthesis.
* [ ] **Expanded Genre Presets:** Add dedicated musical scales, swing/groove templates, and rhythmic patterns for **Italo Disco**, **Afro House**, **Synthwave**, and **French House**.
* [ ] **Stereo Stem Output:** Upgrade the DSP engine from mono to true stereo imaging with auto-panning echoes and wide stereo pads.
* [ ] **Cross-Platform DAW Drag-and-Drop:** Improve direct drag-and-drop or clipboard export for macOS and Linux DAWs.

---

## 🤝 How to Contribute

1. **Fork** this repository.
2. Create a new branch (`git checkout -b feature/your-idea`).
3. Make your improvements and test audio export.
4. Open a **Pull Request** describing what you added or improved!

*Licensed under the MIT License.*




