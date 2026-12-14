#!/usr/bin/env bash
# Rebuild Cortensor demo WITH English narration + burned subtitles.
# Inputs: frames-en/*.jpg (9 slides), narration-en.mp3 (73.56s TTS of
# narration-script-en.txt), subtitles-en.srt.
# Segment boundaries = silence-detected ends of each slide's narration.
# Output: demo-video-en-narrated.mp4 (original silent demo-video-en.mp4 kept).
set -euo pipefail
cd "$(dirname "$0")"
frames=(frames-en/01_title.jpg frames-en/02_apa.jpg frames-en/03_alur.jpg
        frames-en/04_kode.jpg frames-en/05_jalan.jpg frames-en/06_ringkasan.jpg
        frames-en/07_poin.jpg frames-en/08_sumber.jpg frames-en/09_akhir.jpg)
# durations: 7.366 10.152 6.204 11.929 10.231 4.658 7.538 6.010 11.472 (total 75.56)
durs=(7.366 10.152 6.204 11.929 10.231 4.658 7.538 6.010 11.472)
: > /tmp/cortensor-list.txt
for i in "${!frames[@]}"; do
  ffmpeg -y -v error -loop 1 -i "${frames[$i]}" -t "${durs[$i]}" \
    -vf "scale=1280:720,format=yuv420p,fps=30" \
    -c:v libx264 -preset medium -crf 20 "/tmp/cortensor-seg$i.mp4"
  echo "file '/tmp/cortensor-seg$i.mp4'" >> /tmp/cortensor-list.txt
done
ffmpeg -y -v error -f concat -safe 0 -i /tmp/cortensor-list.txt \
  -i narration-en.mp3 \
  -vf "subtitles=subtitles-en.srt:force_style='FontSize=14,PrimaryColour=&HFFFFFF,OutlineColour=&H000000,BorderStyle=1,Outline=2,MarginV=28'" \
  -c:v libx264 -preset medium -crf 20 -c:a aac -b:a 160k -ar 48000 -ac 2 \
  -af "apad=pad_dur=2" -t 75.56 demo-video-en-narrated.mp4
ffprobe -v error -show_entries format=duration,size \
  -show_entries stream=codec_type,codec_name,width,height,sample_rate,channels \
  -of default=noprint_wrappers=1 demo-video-en-narrated.mp4
