import os
import soundfile as sf
from kokoro import KModel, KPipeline

# 10 New Male Voices (Deep, gritty, and older profiles)
new_male_voices = [
    "am_onyx", "am_echo", "am_liam",       # Deep American males
    "bm_george", "bm_lewis", "bm_fable",   # British males (George sounds quite old)
    "bm_daniel", "am_adam", "am_michael", "am_fenrir"
]

output_dir = "horror_voice_tests_batch_2"
os.makedirs(output_dir, exist_ok=True)

pipeline = KPipeline(lang_code='a') 
text = "The old house at the end of the lane has been empty for forty years. But tonight, there is a light in the window."

print("Generating Batch 2: Gritty Male Voices...")
for voice_name in new_male_voices:
    try:
        # Speed 0.8 is perfect for an older, deliberate storyteller
        generator = pipeline(text, voice=voice_name, speed=0.80, split_pattern=r'\n+')
        audio_data = []
        for i, (graphemes, phonemes, audio) in enumerate(generator):
            audio_data.extend(audio)
            
        file_path = os.path.join(output_dir, f"{voice_name}_test.wav")
        sf.write(file_path, audio_data, 24000)
        print(f" -> Saved: {voice_name}")
    except Exception as e:
        print(f" -> Failed: {voice_name}: {e}")
