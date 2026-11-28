import subprocess, sys, shutil
L='src/hooks/logic-hooks.ts'; S='src/pages/next-chats/hooks/use-send-single-message.ts'; H='src/components/message-item/hooks.ts'
muts={
 'M1 no stamp': (L, "{ audio_binary: audio, audioSeq }", "{ audio_binary: audio }"),
 'M2 no drop': (L, "pendingAudio.current = pendingAudio.current.filter(", "void pendingAudio.current.filter("),
 'M3 newest-wins': (L, "...(audio ? { audio_binary: audio, audioSeq } : {}),", "...(d?.audio_binary ? { audioSeq } : {}),"),
 'M4 no reset at start': (L, "      pendingAudio.current = [];\n      if (timer.current)", "      if (timer.current)"),
 'M5 no strip': (S, "].map((m) => omit(m, 'audioSeq')),", "].map((m) => m),"),
 'M6 drop without text guard': (L, "if (answer.answer && delivered !== undefined)", "if (delivered !== undefined)"),
 'M7 no stale reset (F4)': (L, "      setAnswer({} as IAnswer);\n      try {", "      try {"),
 'M8 string-only feed': (H, "const isNewFlush = audioSeq !== undefined && audioSeq !== previous.audioSeq;", "const isNewFlush = false;"),
}
tests=['src/hooks/__tests__/use-send-message-with-sse-audio.test.tsx','src/pages/next-chats/hooks/__tests__/use-send-single-message-audio-seq.test.tsx']
for name,(f,a,b) in muts.items():
    src=open(f).read()
    if src.count(a)!=1: print(name,'ANCHOR MISSING',src.count(a)); continue
    open(f,'w').write(src.replace(a,b))
    try:
        r=subprocess.run(['npx','jest',*tests],capture_output=True,text=True)
        out=r.stdout+r.stderr
        line=[l for l in out.splitlines() if l.startswith('Tests:')]
        print(name, 'KILLED' if r.returncode else 'SURVIVED', line)
    finally:
        open(f,'w').write(src)
