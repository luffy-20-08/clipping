'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useDialog } from '@/components/agent/ui';
import { motion } from 'framer-motion';
import {
  Bot,
  Check,
  Clapperboard,
  Copy,
  Crop,
  Film,
  Image as ImageIcon,
  Layers,
  Loader2,
  Music,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Trash2,
  Type,
  Undo2,
  Upload,
  Volume2,
  Wand2,
  X,
} from 'lucide-react';
import type { ClipOutput } from '@/types';
import { SUBTITLE_FONTS, SUBTITLE_REGISTRY, TEMPLATE_REGISTRY } from '@/lib/registries';
import { fmtTime, useFilmstrip } from './TrimBar';
import SmoothSlider from './SmoothSlider';
import { MEDIA_HELP, NO_REASON, errorText, requestJson } from '@/lib/errors';

// ------------------------------------------------------------------------------------------------
// Types
// ------------------------------------------------------------------------------------------------
interface Word {
  word: string;
  start: number;
  end: number;
}

interface TextLayer {
  id: string;
  text: string;
  start: number;
  end: number;
  x: number;
  y: number;
  size: number;
  color: string;
  outline_color: string;
  outline: number;
  bg: string;
  font: string;
  anim: 'none' | 'pop';
  width: number;
  align: 'left' | 'center' | 'right';
  z: number;
}

interface PictureLayer {
  id: string;
  asset: string;
  url: string;
  start: number;
  end: number;
  x: number;
  y: number;
  w: number;
  opacity: number;
  z: number;
}

interface SoundLayer {
  id: string;
  kind: string;
  at: number;
  volume: number;
}

interface CropBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface StudioData {
  clip_id: string;
  editable: boolean;
  reason?: string;
  title: string;
  source_url: string;
  source_dur: number;
  pad_before: number;
  window: [number, number];
  words: Word[];
  auto_words: Word[];
  current: Record<string, string | boolean>;
  studio: {
    texts?: TextLayer[];
    pictures?: PictureLayer[];
    sounds?: SoundLayer[];
    words?: Word[];
    crop?: CropBox | null;
    music_volume?: number;
    hook_teaser?: boolean;
  };
  reel: boolean;
  sfx_kinds: string[];
  music_moods: { id: string; label: string }[];
  fonts: { id: string; label: string; file: string }[];
}

interface StudioEditorProps {
  clip: ClipOutput;
  apiBase: string;
  aiProvider?: string;
  apiKey?: string;
  onClose: () => void;
  onDone: (clipId: string) => void;
  notify: (type: 'success' | 'error' | 'info', title: string, message?: string) => void;
}

interface AgentMessage {
  role: 'user' | 'agent';
  text: string;
  provider?: string;
  summary?: string[];
}

interface AgentPatch {
  trim?: [number, number] | null;
  style?: Record<string, string | boolean>;
  music_volume?: number | null;
  texts_mode?: 'merge' | 'replace';
  texts?: TextLayer[];
  remove_text_ids?: string[];
  sounds_mode?: 'merge' | 'replace';
  sounds?: SoundLayer[];
  remove_sound_ids?: string[];
  hook_caption?: string | null;
  auto_render?: boolean;
}

interface StudioSnapshot {
  trim: [number, number];
  texts: TextLayer[];
  pictures: PictureLayer[];
  sounds: SoundLayer[];
  style: Record<string, string | boolean>;
  musicVolume: number;
  hookCaption: string | null;
}

type Tool = 'agent' | 'clips' | 'texts' | 'style' | 'music' | 'sounds' | 'effects' | 'crop' | 'picture';

const TOOLS: { id: Tool; label: string; icon: React.ElementType }[] = [
  { id: 'agent', label: 'Agent', icon: Bot },
  { id: 'clips', label: 'Clips', icon: Film },
  { id: 'texts', label: 'Texts', icon: Type },
  { id: 'style', label: 'Style', icon: Layers },
  { id: 'music', label: 'Music', icon: Music },
  { id: 'sounds', label: 'Sounds', icon: Volume2 },
  { id: 'effects', label: 'Effects', icon: Sparkles },
  { id: 'crop', label: 'Crop', icon: Crop },
  { id: 'picture', label: 'Picture', icon: ImageIcon },
];

const AGENT_PRESETS: { label: string; prompt: string }[] = [
  { label: 'Punchy Hook + Boom', prompt: 'Tighten dead air, add a riser before the peak and a bass drop on it, and add a bold opening hook.' },
  { label: 'Clean & Tight', prompt: 'Trim leading and trailing dead air, enable dead-air removal, and switch captions to Hormozi.' },
  { label: 'Viral Gaming', prompt: 'Use split screen or zoom punch, add hype background music, and sync whoosh + impact sound effects.' },
  { label: 'Chill Story', prompt: 'Switch to blurred background, minimalist captions, and chill lo-fi background music.' },
];

const SFX_LABEL: Record<string, string> = {
  whoosh: 'Whoosh', swoosh: 'Swoosh', riser: 'Riser', impact: 'Impact', bass_drop: 'Bass drop', thud: 'Thud',
  pop: 'Pop', click: 'Click', ding: 'Ding', sparkle: 'Sparkle', coin: 'Coin', level_up: 'Level up', glitch: 'Glitch',
  zap: 'Zap', record_scratch: 'Record scratch', shutter: 'Camera', heartbeat: 'Heartbeat', drum_roll: 'Drum roll',
  cymbal: 'Cymbal', airhorn: 'Airhorn', boing: 'Boing', error: 'Error', tick: 'Tick',
  cash_register: 'Cash register', explosion: 'Explosion', punch: 'Punch', crowd_cheer: 'Crowd cheer', laugh_track: 'Laugh track',
  sad_trombone: 'Sad trombone', siren: 'Siren', tire_screech: 'Tire screech', car_crash: 'Car crash', glass_break: 'Glass break',
  gunshot: 'Gunshot', crickets: 'Crickets', applause: 'Applause', gasp: 'Gasp', car_horn: 'Car horn', engine_rev: 'Engine rev',
  slap: 'Slap', notification: 'Notification', typing: 'Typing', thunder: 'Thunder', alarm: 'Alarm', door_slam: 'Door slam',
};

const TEXT_PRESETS: { label: string; patch: Partial<TextLayer> }[] = [
  { label: 'Hook (top)', patch: { text: 'Wait for it... 😭', y: 0.16, size: 84, color: '#FFFFFF', font: 'impact', anim: 'pop' } },
  { label: 'Meme', patch: { text: 'BRO WHAT 💀', y: 0.5, size: 96, color: '#FFE600', font: 'impact', anim: 'pop' } },
  { label: 'Label box', patch: { text: 'Part 1', y: 0.08, size: 54, color: '#FFFFFF', bg: '#7C3AEDE6', outline: 0, font: 'Montserrat-900.ttf' } },
  { label: 'Subscribe', patch: { text: 'Follow for more 🔥', y: 0.86, size: 60, color: '#FFFFFF', bg: '#E11D48E6', outline: 0, font: 'Poppins-800.ttf' } },
];

const uid = () => Math.random().toString(36).slice(2, 10);
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const STAGE_W = 1080;

/** Words -> caption phrases (up to 4 words, split at pauses), for the captions track. */
function phrases(words: Word[]): { i0: number; i1: number; start: number; end: number; text: string }[] {
  const out: { i0: number; i1: number; start: number; end: number; text: string }[] = [];
  let cur: number[] = [];
  const flush = () => {
    if (!cur.length) return;
    const a = cur[0];
    const b = cur[cur.length - 1];
    out.push({ i0: a, i1: b, start: words[a].start, end: words[b].end, text: cur.map((i) => words[i].word.trim()).join(' ') });
    cur = [];
  };
  words.forEach((w, i) => {
    if (cur.length && (cur.length >= 4 || w.start - words[cur[cur.length - 1]].end > 0.6 || /[.!?]$/.test(words[cur[cur.length - 1]].word.trim()))) flush();
    cur.push(i);
  });
  flush();
  return out;
}

// ------------------------------------------------------------------------------------------------
// Small controls
// ------------------------------------------------------------------------------------------------
function Toggle({ on, onClick, label, hint }: { on: boolean; onClick: () => void; label: string; hint?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full flex items-center justify-between gap-3 p-3 rounded-xl border text-left transition-colors cursor-pointer ${
        on ? 'border-[var(--sign)] bg-[var(--sign)]/15' : 'border-slate-800 bg-slate-950/40 hover:border-slate-700'
      }`}
    >
      <span>
        <span className="block text-xs font-bold text-white">{label}</span>
        {hint && <span className="block text-xs text-slate-400">{hint}</span>}
      </span>
      <span className={`relative w-9 h-5 rounded-full transition-colors shrink-0 ${on ? 'bg-violet-600' : 'bg-slate-700'}`}>
        <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-slate-50 shadow transition-all ${on ? 'left-[18px]' : 'left-0.5'}`} />
      </span>
    </button>
  );
}

function Num({ label, value, onChange, step = 0.1, min, max }: { label: string; value: number; onChange: (v: number) => void; step?: number; min?: number; max?: number }) {
  return (
    <label className="block space-y-1">
      <span className="text-xs text-slate-400">{label}</span>
      <input
        type="number"
        value={Number(value.toFixed(2))}
        step={step}
        min={min}
        max={max}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full bg-slate-950/60 border border-slate-800 rounded-xl px-2.5 py-1.5 text-xs font-mono text-slate-100 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]"
      />
    </label>
  );
}

function Slider({ label, value, onChange, min, max, step, fmt }: { label: string; value: number; onChange: (v: number) => void; min: number; max: number; step: number; fmt?: (v: number) => string }) {
  return (
    <div className="space-y-1.5">
      <div className="flex justify-between items-center text-xs">
        <span className="text-slate-400 font-medium">{label}</span>
        <span className="font-mono font-semibold text-slate-200 px-2 py-0.5 rounded-xl bg-slate-950/60 border border-slate-800">
          {fmt ? fmt(value) : value}
        </span>
      </div>
      <SmoothSlider min={min} max={max} step={step} value={value} onChange={onChange} label={label} compact />
    </div>
  );
}

const inputCls =
  'w-full bg-slate-950/60 border border-slate-800 rounded-xl px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[var(--sign)]';
const chipCls = (on: boolean) =>
  `relative px-3 py-2 rounded-xl border text-left transition-colors cursor-pointer ${
    on ? 'border-[var(--sign)] bg-[var(--sign)]/15 text-white' : 'border-slate-800 bg-slate-950/40 text-slate-300 hover:border-slate-600'
  }`;

// ------------------------------------------------------------------------------------------------
// Studio
// ------------------------------------------------------------------------------------------------
/**
 * The Studio: a clip opened with its layers apart. The footage (with extra seconds around the
 * clip) is trimmed on the Video track; captions, texts, pictures, music and sound effects each have
 * their own track. Render re-makes the clip from the original footage with all layers.
 */
export default function StudioEditor({ clip, apiBase, aiProvider = 'local', apiKey = '', onClose, onDone, notify }: StudioEditorProps) {
  const [data, setData] = useState<StudioData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>('agent');
  const [trim, setTrim] = useState<[number, number]>([0, 0]);
  const [words, setWords] = useState<Word[]>([]);
  const [wordsEdited, setWordsEdited] = useState(false);
  const [texts, setTexts] = useState<TextLayer[]>([]);
  const [pictures, setPictures] = useState<PictureLayer[]>([]);
  const [sounds, setSounds] = useState<SoundLayer[]>([]);
  const [style, setStyle] = useState<Record<string, string | boolean>>({});
  const [musicVolume, setMusicVolume] = useState(0.25);
  const [hookCaptionOverride, setHookCaptionOverride] = useState<string | null>(null);
  const [agentPrompt, setAgentPrompt] = useState('');
  const [agentBusy, setAgentBusy] = useState(false);
  const [agentHistory, setAgentHistory] = useState<AgentMessage[]>([]);
  const [agentUndo, setAgentUndo] = useState<StudioSnapshot[]>([]);
  const [crop, setCrop] = useState<CropBox | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [selPhrase, setSelPhrase] = useState<number | null>(null);
  const [time, setTime] = useState(0); // source seconds
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState('');
  const [uploading, setUploading] = useState(false);
  const [vidSize, setVidSize] = useState<[number, number]>([1920, 1080]);
  const [stageW, setStageW] = useState(300);
  const [audioPlaying, setAudioPlaying] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const tracksRef = useRef<HTMLDivElement | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const pollRef = useRef<number | null>(null);
  const dragRef = useRef<null | {
    kind: string;
    id?: string;
    x0: number;
    y0: number;
    v0: number[];
  }>(null);

  // ---------------------------------------------------------------- load
  const dialog = useDialog(true, () => undefined);

  useEffect(() => {
    let alive = true;
    requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/studio`)
      .then((d) => {
        if (!alive) return;
        setData(d);
        if (!d.editable) return;
        setTrim([d.window[0], d.window[1]]);
        setWords(d.words || []);
        setWordsEdited(Boolean(d.studio?.words));
        setTexts(d.studio?.texts || []);
        setPictures(d.studio?.pictures || []);
        setSounds(d.studio?.sounds || []);
        setCrop(d.studio?.crop || null);
        setMusicVolume(d.studio?.music_volume ?? 0.25);
        setStyle({ ...d.current, hook_teaser: d.studio?.hook_teaser ?? d.current.hook_teaser, reel_format: Boolean(d.reel) });
        setTime(d.window[0]);
      })
      .catch((e) => alive && setLoadError(errorText(e)));
    return () => {
      alive = false;
      if (pollRef.current) window.clearInterval(pollRef.current);
      audioRef.current?.pause();
    };
  }, [apiBase, clip.id]);

  // stage size (9:16 box) follows the window
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setStageW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, [data]);

  const srcDur = data?.source_dur || 0;
  const clipLen = trim[1] - trim[0];
  const tClip = time - trim[0]; // seconds into the finished clip
  const k = stageW / STAGE_W; // stage px per output px
  const film = useFilmstrip(data ? `${apiBase}${data.source_url}` : null, srcDur, 16);
  const phraseList = useMemo(() => phrases(words), [words]);
  const fontFaces = useMemo(
    () =>
      (data?.fonts || [])
        .filter((f) => f.file)
        .map((f) => `@font-face{font-family:'studio-${f.id}';src:url('${apiBase}/api/fonts/${f.file}') format('truetype');font-display:swap;}`)
        .join(''),
    [data, apiBase],
  );
  const fontCss = (id: string) => (id && id !== 'impact' ? `'studio-${id}', Impact, sans-serif` : 'Impact, Haettenschweiler, sans-serif');

  // ---------------------------------------------------------------- playback
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let raf = 0;
    const loop = () => {
      setTime(v.currentTime);
      if (!v.paused && v.currentTime >= trim[1] - 0.03) {
        v.currentTime = trim[0];
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    v.addEventListener('play', onPlay);
    v.addEventListener('pause', onPause);
    return () => {
      cancelAnimationFrame(raf);
      v.removeEventListener('play', onPlay);
      v.removeEventListener('pause', onPause);
    };
  }, [trim, data]);

  // Sound effects play along in the preview.
  const lastT = useRef(0);
  useEffect(() => {
    if (!playing) {
      lastT.current = tClip;
      return;
    }
    const prev = lastT.current;
    lastT.current = tClip;
    if (tClip < prev) return;
    for (const s of sounds) {
      if (s.at > prev && s.at <= tClip) {
        const a = new Audio(`${apiBase}/api/previews/sfx/${s.kind}`);
        a.volume = clamp(s.volume, 0, 1);
        void a.play().catch(() => undefined);
      }
    }
  }, [tClip, playing, sounds, apiBase]);

  const seek = (src: number) => {
    const v = videoRef.current;
    const t = clamp(src, 0, srcDur);
    if (v) v.currentTime = t;
    setTime(t);
  };
  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      if (v.currentTime < trim[0] || v.currentTime >= trim[1] - 0.05) v.currentTime = trim[0];
      void v.play().catch((e) => {
        if (e?.name !== 'AbortError') notify('error', 'This video could not be played', MEDIA_HELP);
      });
    } else v.pause();
  };

  // ---------------------------------------------------------------- layers
  const addText = (patch: Partial<TextLayer> = {}) => {
    const at = clamp(tClip, 0, Math.max(0, clipLen - 0.5));
    const t: TextLayer = {
      id: uid(), text: 'Your text', start: at, end: Math.min(clipLen, at + 3), x: 0.5, y: 0.3, size: 72,
      color: '#FFFFFF', outline_color: '#000000', outline: 6, bg: '', font: 'impact', anim: 'none', width: 0.85,
      align: 'center', z: texts.length + pictures.length + 1, ...patch,
    };
    setTexts((l) => [...l, t]);
    setSelected(t.id);
    setTool('texts');
  };
  const updText = (id: string, p: Partial<TextLayer>) => setTexts((l) => l.map((t) => (t.id === id ? { ...t, ...p } : t)));
  const updPic = (id: string, p: Partial<PictureLayer>) => setPictures((l) => l.map((t) => (t.id === id ? { ...t, ...p } : t)));
  const updSound = (id: string, p: Partial<SoundLayer>) => setSounds((l) => l.map((t) => (t.id === id ? { ...t, ...p } : t)));
  const removeLayer = (id: string) => {
    setTexts((l) => l.filter((t) => t.id !== id));
    setPictures((l) => l.filter((t) => t.id !== id));
    setSounds((l) => l.filter((t) => t.id !== id));
    if (selected === id) setSelected(null);
  };
  const addSound = (kind: string) => {
    const s: SoundLayer = { id: uid(), kind, at: clamp(tClip, 0, Math.max(0, clipLen - 0.1)), volume: 0.6 };
    setSounds((l) => [...l, s].sort((a, b) => a.at - b.at));
    setSelected(s.id);
  };
  const hear = (url: string, key: string) => {
    const a = audioRef.current ?? (audioRef.current = new Audio());
    if (audioPlaying === key) {
      a.pause();
      setAudioPlaying(null);
      return;
    }
    a.pause();
    a.setAttribute('src', url);
    a.addEventListener('ended', () => setAudioPlaying(null), { once: true });
    setAudioPlaying(key);
    void a.play().catch((e) => {
      if (e?.name === 'AbortError') return; // stopped or switched before it began
      setAudioPlaying(null);
      notify('error', 'Could not play this sound', 'Check that the backend is on, then press play again.');
    });
  };

  const uploadPicture = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const d = await requestJson(`${apiBase}/api/studio/assets`, { method: 'POST', body: fd });
      const at = clamp(tClip, 0, Math.max(0, clipLen - 0.5));
      const p: PictureLayer = {
        id: uid(), asset: d.asset, url: d.url, start: at, end: clipLen, x: 0.5, y: 0.35, w: 0.4, opacity: 1,
        z: texts.length + pictures.length + 1,
      };
      setPictures((l) => [...l, p]);
      setSelected(p.id);
    } catch (e) {
      notify('error', 'Could not add the picture', errorText(e));
    } finally {
      setUploading(false);
    }
  };

  const editPhrase = (pi: number, text: string) => {
    const ph = phraseList[pi];
    if (!ph) return;
    const newWords = text.split(/\s+/).filter(Boolean);
    const old = words.slice(ph.i0, ph.i1 + 1);
    let repl: Word[];
    if (newWords.length === old.length) repl = old.map((w, i) => ({ ...w, word: newWords[i] }));
    else {
      const span = Math.max(0.2, ph.end - ph.start);
      const each = span / Math.max(1, newWords.length);
      repl = newWords.map((w, i) => ({ word: w, start: ph.start + i * each, end: ph.start + (i + 1) * each }));
    }
    setWords((ws) => [...ws.slice(0, ph.i0), ...repl, ...ws.slice(ph.i1 + 1)]);
    setWordsEdited(true);
  };

  // ---------------------------------------------------------------- unsaved changes
  const snapshot = JSON.stringify([trim, texts, pictures, sounds, crop, musicVolume, style, wordsEdited ? words : null]);
  const [firstSnap, setFirstSnap] = useState<string | null>(null);
  useEffect(() => {
    if (!data?.editable || firstSnap !== null || !Object.keys(style).length) return;
    const t = window.setTimeout(() => setFirstSnap(snapshot), 0);
    return () => window.clearTimeout(t);
  }, [data, style, snapshot, firstSnap]);
  const dirty = firstSnap !== null && firstSnap !== snapshot;
  const close = () => {
    if (busy) return;
    if (dirty && !window.confirm('Close the Studio? Your changes are not rendered yet and will be lost.')) return;
    onClose();
  };

  // keyboard: space play/pause, delete removes the selected layer
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.code === 'Space') {
        e.preventDefault();
        togglePlay();
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && selected) {
        removeLayer(selected);
      } else if (e.key === 'Escape') close();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // ---------------------------------------------------------------- dragging (stage + tracks)
  const pxPerSec = () => (tracksRef.current?.clientWidth || 1) / Math.max(0.001, srcDur);

  const startDrag = (kind: string, id: string | undefined, v0: number[]) => (e: React.PointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    dragRef.current = { kind, id, x0: e.clientX, y0: e.clientY, v0 };
    if (id) setSelected(id);
    videoRef.current?.pause();
  };

  const onDragMove = (e: React.PointerEvent) => {
    const d = dragRef.current;
    if (!d) return;
    const dx = e.clientX - d.x0;
    const dy = e.clientY - d.y0;
    const ds = dx / pxPerSec();
    const H = (stageW * 16) / 9;
    const r1 = (n: number) => Math.round(n * 10) / 10;
    switch (d.kind) {
      case 'stage-text':
        updText(d.id!, { x: clamp(d.v0[0] + dx / stageW, 0, 1), y: clamp(d.v0[1] + dy / H, 0, 1) });
        break;
      case 'stage-pic':
        updPic(d.id!, { x: clamp(d.v0[0] + dx / stageW, 0, 1), y: clamp(d.v0[1] + dy / H, 0, 1) });
        break;
      case 'pic-size':
        updPic(d.id!, { w: clamp(d.v0[0] + (2 * dx) / stageW, 0.05, 1) });
        break;
      case 'trim-start': {
        const a = r1(clamp(d.v0[0] + ds, 0, trim[1] - 1));
        setTrim([a, trim[1]]);
        seek(a);
        break;
      }
      case 'trim-end': {
        const b = r1(clamp(d.v0[1] + ds, trim[0] + 1, srcDur));
        setTrim([trim[0], b]);
        seek(b - 0.05);
        break;
      }
      case 'trim-move': {
        const len = d.v0[1] - d.v0[0];
        const a = r1(clamp(d.v0[0] + ds, 0, srcDur - len));
        setTrim([a, a + len]);
        break;
      }
      case 'block-move': {
        const len = d.v0[1] - d.v0[0];
        const a = r1(clamp(d.v0[0] + ds, 0, Math.max(0, clipLen - len)));
        updText(d.id!, { start: a, end: a + len });
        updPic(d.id!, { start: a, end: a + len });
        break;
      }
      case 'block-start': {
        const a = r1(clamp(d.v0[0] + ds, 0, d.v0[1] - 0.2));
        updText(d.id!, { start: a });
        updPic(d.id!, { start: a });
        break;
      }
      case 'block-end': {
        const b = r1(clamp(d.v0[1] + ds, d.v0[0] + 0.2, clipLen));
        updText(d.id!, { end: b });
        updPic(d.id!, { end: b });
        break;
      }
      case 'sound':
        updSound(d.id!, { at: Math.round(clamp(d.v0[0] + ds, 0, Math.max(0, clipLen - 0.1)) * 20) / 20 });
        break;
      case 'crop-move': {
        if (!crop) break;
        const box = stageRef.current?.getBoundingClientRect();
        const fw = box?.width || 1;
        setCrop({ ...crop, x: clamp(d.v0[0] + dx / fw, 0, 1 - crop.w), y: clamp(d.v0[1] + dy / (fw * (vidSize[1] / vidSize[0])), 0, 1 - crop.h) });
        break;
      }
      case 'seek':
        seek(d.v0[0] + ds);
        break;
    }
  };
  const onDragEnd = () => {
    dragRef.current = null;
  };

  // ---------------------------------------------------------------- crop
  const cropFor = (w: number): CropBox => {
    // a 9:16 box in source pixels -> fractions of the frame
    const [vw, vh] = vidSize;
    const h = clamp((w * vw * 16) / 9 / vh, 0.05, 1);
    const ww = (h * vh * 9) / 16 / vw;
    return { x: clamp(0.5 - ww / 2, 0, 1 - ww), y: clamp(0.5 - h / 2, 0, 1 - h), w: ww, h };
  };
  const maxCropW = Math.min(1, (vidSize[1] * 9) / 16 / vidSize[0]);

  // ---------------------------------------------------------------- render
  const render = async (overrides?: {
    trim?: [number, number];
    texts?: TextLayer[];
    sounds?: SoundLayer[];
    style?: Record<string, string | boolean>;
    musicVolume?: number;
    hookCaption?: string | null;
  }) => {
    if (!data || busy) return;
    videoRef.current?.pause();
    setBusy(true);
    setStage('Starting...');
    const effTrim = overrides?.trim ?? trim;
    const effLen = effTrim[1] - effTrim[0];
    const effTexts = overrides?.texts ?? texts;
    const effSounds = overrides?.sounds ?? sounds;
    const effStyle = overrides?.style ?? style;
    const effMusicVol = overrides?.musicVolume ?? musicVolume;
    const effHookCap = overrides?.hookCaption !== undefined ? overrides.hookCaption : hookCaptionOverride;
    const body: Record<string, unknown> = {
      trim: effTrim,
      template: effStyle.template,
      subtitle_style: effStyle.subtitle_style,
      text_color: effStyle.text_color || '',
      highlight_color: effStyle.highlight_color || '',
      bg_music: Boolean(effStyle.bg_music),
      music_mood: effStyle.music_mood || 'auto',
      remove_silence: Boolean(effStyle.remove_silence),
      enable_progress_bar: Boolean(effStyle.enable_progress_bar),
      profanity_censor: Boolean(effStyle.profanity_censor),
      facecam_position: effStyle.facecam_position || 'auto',
      ...(data.reel ? { reel_format: Boolean(effStyle.reel_format) } : {}),
      ...(effHookCap ? { hook_caption: effHookCap } : {}),
      studio: {
        texts: effTexts.map((t) => ({ ...t, start: clamp(t.start, 0, effLen), end: clamp(t.end, 0, effLen) })),
        pictures: pictures.map((p) => ({ ...p, start: clamp(p.start, 0, effLen), end: clamp(p.end, 0, effLen) })),
        sounds: effSounds,
        words: wordsEdited ? words : null,
        crop,
        music_volume: effMusicVol,
        hook_teaser: Boolean(effStyle.hook_teaser),
      },
    };
    try {
      await requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/edit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      let missed = 0;
      pollRef.current = window.setInterval(async () => {
        try {
          const st = await requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/edit/status`);
          missed = 0;
          if (st.status === 'idle') {
            st.status = 'failed';
            st.error = 'The backend restarted during the edit. Your old clip is unchanged. Save again to redo it.';
          }
          if (st.stage) setStage(st.stage);
          if (st.status === 'done' || st.status === 'failed') {
            if (pollRef.current) window.clearInterval(pollRef.current);
            setBusy(false);
            if (st.status === 'done') {
              notify('success', 'Studio render done', 'Your clip was re-made with every layer.');
              onDone(clip.id);
            } else notify('error', 'Could not render the clip', st.error || NO_REASON);
          }
        } catch (e) {
          // a hiccup is not a failure; about 15 s without an answer is
          missed += 1;
          if (missed < 10 || !pollRef.current) return;
          window.clearInterval(pollRef.current);
          pollRef.current = null;
          setBusy(false);
          notify('error', 'Could not render the clip', errorText(e));
        }
      }, 1500);
    } catch (e) {
      setBusy(false);
      notify('error', 'Could not start the render', errorText(e));
    }
  };

  // ---------------------------------------------------------------- reels agent
  const runAgent = async (instructionText: string) => {
    if (!data?.editable || agentBusy || busy) return;
    const trimmed = instructionText.trim();
    const userLabel = trimmed || 'Auto-Edit this Reel for maximum retention';
    setAgentBusy(true);
    setAgentHistory((h) => [...h, { role: 'user', text: userLabel }]);
    if (trimmed) setAgentPrompt('');
    try {
      const res = await requestJson(`${apiBase}/api/library/${encodeURIComponent(clip.id)}/agent`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          instruction: trimmed,
          state: {
            trim,
            source_dur: srcDur,
            style,
            music_volume: musicVolume,
            texts,
            pictures,
            sounds,
            words,
          },
          history: agentHistory.slice(-6).map((m) => ({ role: m.role, text: m.text })),
          ai_provider: aiProvider !== 'local' ? aiProvider : undefined,
          api_key: aiProvider !== 'local' && apiKey ? apiKey : undefined,
        }),
      });
      const p: AgentPatch = res.patch || {};

      // Save undo snapshot before mutating Studio layers
      setAgentUndo((u) => [
        ...u.slice(-9),
        { trim: [...trim] as [number, number], texts, pictures, sounds, style: { ...style }, musicVolume, hookCaption: hookCaptionOverride },
      ]);

      let nextTrim = trim;
      if (Array.isArray(p.trim) && p.trim.length === 2) {
        const a = clamp(Number(p.trim[0]), 0, Math.max(0, srcDur - 1.5));
        const b = clamp(Number(p.trim[1]), a + 1.5, srcDur);
        nextTrim = [a, b];
        setTrim(nextTrim);
        seek(a);
      }

      const nextStyle = p.style && Object.keys(p.style).length ? { ...style, ...p.style } : style;
      if (nextStyle !== style) setStyle(nextStyle);

      const nextMusicVol = typeof p.music_volume === 'number' ? clamp(p.music_volume, 0.05, 0.8) : musicVolume;
      if (nextMusicVol !== musicVolume) setMusicVolume(nextMusicVol);

      const rmTextIds = new Set(p.remove_text_ids || []);
      let nextTexts = texts.filter((t) => !rmTextIds.has(t.id));
      if (p.texts_mode === 'replace') nextTexts = [...(p.texts || [])];
      else if (p.texts?.length) nextTexts = [...nextTexts, ...p.texts];
      setTexts(nextTexts);

      const rmSoundIds = new Set(p.remove_sound_ids || []);
      let nextSounds = sounds.filter((s) => !rmSoundIds.has(s.id));
      if (p.sounds_mode === 'replace') nextSounds = [...(p.sounds || [])];
      else if (p.sounds?.length) nextSounds = [...nextSounds, ...p.sounds];
      nextSounds.sort((a, b) => a.at - b.at);
      setSounds(nextSounds);

      let nextHookCap = hookCaptionOverride;
      if (p.hook_caption) {
        nextHookCap = p.hook_caption;
        setHookCaptionOverride(nextHookCap);
      }

      setAgentHistory((h) => [
        ...h,
        {
          role: 'agent',
          text: res.reply || 'Updated your Reel in Studio.',
          provider: res.provider_used,
          summary: Array.isArray(res.summary) ? res.summary : [],
        },
      ]);

      if (p.auto_render) {
        void render({
          trim: nextTrim,
          texts: nextTexts,
          sounds: nextSounds,
          style: nextStyle,
          musicVolume: nextMusicVol,
          hookCaption: nextHookCap,
        });
      }
    } catch (e) {
      const msg = errorText(e);
      setAgentHistory((h) => [...h, { role: 'agent', text: `Could not apply edit: ${msg}` }]);
      notify('error', 'Reels Agent failed', msg);
    } finally {
      setAgentBusy(false);
    }
  };

  const undoAgentEdit = () => {
    const prev = agentUndo[agentUndo.length - 1];
    if (!prev) return;
    setAgentUndo((u) => u.slice(0, -1));
    setTrim(prev.trim);
    setTexts(prev.texts);
    setPictures(prev.pictures);
    setSounds(prev.sounds);
    setStyle(prev.style);
    setMusicVolume(prev.musicVolume);
    setHookCaptionOverride(prev.hookCaption);
    seek(prev.trim[0]);
    notify('info', 'Undid the agent’s last edit');
  };

  // ---------------------------------------------------------------- derived
  const selText = texts.find((t) => t.id === selected);
  const selPic = pictures.find((t) => t.id === selected);
  const selSound = sounds.find((t) => t.id === selected);
  const curPhrase = phraseList.find((p) => time >= p.start && time <= p.end + 0.15);
  const capColor = String(style.text_color || '#FFFFFF');
  const hiColor = String(style.highlight_color || '#FFE600');
  const pctS = (src: number) => `${(clamp(src, 0, srcDur) / Math.max(0.001, srcDur)) * 100}%`;
  const pctC = (c: number) => pctS(c + trim[0]);
  const stageH = (stageW * 16) / 9;

  // video placement inside the 9:16 stage
  const vStyle: React.CSSProperties = (() => {
    const [vw, vh] = vidSize;
    if (crop) {
      const sc = stageW / (crop.w * vw);
      return { position: 'absolute', width: vw * sc, height: vh * sc, left: -crop.x * vw * sc, top: -crop.y * vh * sc, maxWidth: 'none' };
    }
    return { position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain' };
  })();

  // ---------------------------------------------------------------- UI
  return (
    <motion.div
      ref={dialog}
      role="dialog"
      aria-modal="true"
      aria-label={`Studio: ${clip.title}`}
      className="fixed inset-0 z-[85] bg-slate-950 flex flex-col"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      onPointerMove={onDragMove}
      onPointerUp={onDragEnd}
      onPointerCancel={onDragEnd}
    >
      <style>{fontFaces}</style>
      {/* Header */}
      <div className="h-14 px-6 flex items-center justify-between gap-4 border-b border-slate-800 bg-slate-900 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <span className="w-8 h-8 rounded-xl bg-blue-600 flex items-center justify-center shrink-0">
            <Clapperboard className="w-4 h-4 text-white" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-bold text-white leading-tight">Studio</p>
            <p className="text-xs text-slate-400 truncate">{data?.title || clip.postTitle || clip.title}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {busy && (
            <span className="hidden md:flex items-center gap-2 text-xs text-slate-300">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-300" /> {stage}
            </span>
          )}
          <button
            type="button"
            onClick={close}
            disabled={busy}
            className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-300 hover:text-white hover:bg-slate-800 transition cursor-pointer disabled:opacity-40"
          >
            Close
          </button>
          <button
            type="button"
            onClick={() => void render()}
            disabled={busy || !data?.editable}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold shadow-lg disabled:opacity-50 cursor-pointer transition"
          >
            {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Wand2 className="w-4 h-4" />}
            {busy ? 'Rendering...' : 'Render clip'}
          </button>
          <button type="button" onClick={close} disabled={busy} aria-label="Close Studio" className="p-2 rounded-xl hover:bg-slate-800 text-slate-400 cursor-pointer disabled:opacity-40">
            <X className="w-5 h-5" />
          </button>
        </div>
      </div>

      {!data && !loadError && (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-slate-400 text-xs">
          <Loader2 className="w-8 h-8 animate-spin text-slate-300" />
          Opening the clip in the Studio (writing the captions for the extra footage the first time)...
        </div>
      )}
      {loadError && (
        <div className="flex-1 flex items-center justify-center p-6">
          <p className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-xl p-4 max-w-lg">
            Could not open the Studio: {loadError}. Is the backend running and restarted after the update?
          </p>
        </div>
      )}
      {data && !data.editable && (
        <div className="flex-1 flex items-center justify-center p-6">
          <p className="text-sm text-slate-300 bg-slate-900 border border-slate-800 rounded-xl p-6 max-w-lg">{data.reason}</p>
        </div>
      )}

      {data?.editable && (
        <>
          <div className="flex-1 min-h-0 flex">
            {/* Tool rail */}
            <nav className="w-20 shrink-0 border-r border-slate-800 bg-slate-900 flex flex-col items-center py-3 gap-1.5 overflow-y-auto">
              {TOOLS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTool(t.id)}
                  className={`w-16 py-2 rounded-xl flex flex-col items-center gap-1 text-xs font-semibold transition-colors cursor-pointer ${
                    tool === t.id ? 'bg-[var(--sign)]/15 border border-[var(--sign)] text-white' : 'text-slate-400 hover:text-white hover:bg-slate-800'
                  }`}
                >
                  <t.icon className={`w-5 h-5 ${tool === t.id ? 'text-slate-300' : ''}`} />
                  {t.label}
                </button>
              ))}
            </nav>

            {/* Panel */}
            <aside className="w-80 shrink-0 border-r border-slate-800 bg-slate-900/70 overflow-y-auto p-6 space-y-5">
              {tool === 'agent' && (
                <div className="space-y-4 flex flex-col">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-7 h-7 rounded-xl bg-[var(--sign)]/15 border border-[var(--sign)] flex items-center justify-center text-slate-300">
                        <Bot className="w-4 h-4" />
                      </span>
                      <div>
                        <h3 className="text-base sign-type text-white leading-tight">Agent</h3>
                        <p className="text-xs text-slate-400">
                          {aiProvider === 'local' ? 'Runs on this computer' : `Uses ${aiProvider}`}
                        </p>
                      </div>
                    </div>
                    {agentUndo.length > 0 && (
                      <button
                        type="button"
                        onClick={undoAgentEdit}
                        disabled={agentBusy || busy}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 cursor-pointer disabled:opacity-40"
                        title="Undo the agent's last edit"
                      >
                        <Undo2 className="w-3 h-3" /> Undo
                      </button>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => void runAgent('')}
                    disabled={agentBusy || busy}
                    className="btn btn-main w-full"
                  >
                    {agentBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                    {agentBusy ? 'Editing' : 'Edit it for me'}
                  </button>

                  <div className="space-y-1.5">
                    <p className="text-xs font-bold text-slate-400">Quick edits</p>
                    <div className="grid grid-cols-2 gap-1.5">
                      {AGENT_PRESETS.map((p) => (
                        <button
                          key={p.label}
                          type="button"
                          disabled={agentBusy || busy}
                          onClick={() => void runAgent(p.prompt)}
                          className={`${chipCls(false)} px-2.5 py-2 text-xs font-semibold disabled:opacity-40`}
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {hookCaptionOverride && (
                    <div className="p-2.5 rounded-xl bg-[var(--sign)]/15 border border-[var(--sign)] text-xs text-violet-200">
                      <span className="font-bold block text-xs uppercase text-slate-300">Reel Hook Caption</span>
                      {hookCaptionOverride}
                    </div>
                  )}

                  <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                    {agentHistory.length === 0 ? (
                      <p className="text-xs text-slate-400 leading-relaxed bg-slate-950/50 border border-slate-800/80 rounded-xl p-3">
                        Tell me how to edit this clip, for example <span className="text-slate-200">&ldquo;trim the dead air, add a riser and boom on the drop, add &apos;BRO WHAT 💀&apos; at the top, and switch to Beast Mode captions&rdquo;</span>. You see the changes here before you render.
                      </p>
                    ) : (
                      agentHistory.map((m, idx) => (
                        <div
                          key={idx}
                          className={`rounded-xl p-2.5 text-xs leading-relaxed ${
                            m.role === 'user'
                              ? 'bg-[var(--sign)]/15 border border-[var(--sign)] text-blue-100 ml-4'
                              : 'bg-slate-950/70 border border-slate-800 text-slate-200 mr-2'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 mb-0.5">
                            <span className="text-xs font-bold uppercase tracking-wider text-slate-400">
                              {m.role === 'user' ? 'You' : 'Reels Agent'}
                            </span>
                            {m.provider && (
                              <span className="text-[9px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                                {m.provider}
                              </span>
                            )}
                          </div>
                          <p>{m.text}</p>
                          {m.summary && m.summary.length > 0 && (
                            <ul className="mt-1.5 space-y-0.5 text-xs text-emerald-300 list-disc list-inside">
                              {m.summary.map((s, si) => (
                                <li key={si}>{s}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ))
                    )}
                  </div>

                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (agentPrompt.trim()) void runAgent(agentPrompt);
                    }}
                    className="space-y-2 pt-1 border-t border-slate-800"
                  >
                    <textarea
                      value={agentPrompt}
                      onChange={(e) => setAgentPrompt(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.shiftKey) {
                          e.preventDefault();
                          if (agentPrompt.trim()) void runAgent(agentPrompt);
                        }
                      }}
                      rows={2}
                      placeholder="Ask the agent to cut, add SFX, text, music, or style..."
                      className={`${inputCls} resize-none`}
                      disabled={agentBusy || busy}
                    />
                    <button
                      type="submit"
                      disabled={agentBusy || busy || !agentPrompt.trim()}
                      className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 hover:bg-violet-600 text-white text-xs font-bold transition disabled:opacity-40 cursor-pointer"
                    >
                      {agentBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                      Make these edits
                    </button>
                  </form>
                </div>
              )}

              {tool === 'clips' && (
                <div className="space-y-4">
                  <h3 className="text-base sign-type text-white">Clip start and end</h3>
                  <p className="text-xs text-slate-400">
                    Drag the handles on the Video track below.{' '}
                    {data.pad_before > 0.5 || srcDur - data.window[1] > 0.5
                      ? `The footage has about ${Math.round(Math.max(data.pad_before, srcDur - data.window[1]))} s extra around the clip, so you can also make it longer.`
                      : 'This clip was made before clips kept extra footage, so it can only be made shorter.'}
                  </p>
                  <div className="grid grid-cols-2 gap-3">
                    <Num label="Start (s)" value={trim[0]} onChange={(v) => setTrim([clamp(v, 0, trim[1] - 1), trim[1]])} />
                    <Num label="End (s)" value={trim[1]} onChange={(v) => setTrim([trim[0], clamp(v, trim[0] + 1, srcDur)])} />
                  </div>
                  <p className="text-xs font-mono text-slate-300">Length {clipLen.toFixed(1)} s (footage {srcDur.toFixed(1)} s)</p>
                  <div className="grid grid-cols-2 gap-2">
                    <button type="button" onClick={() => setTrim([clamp(time, 0, trim[1] - 1), trim[1]])} className={chipCls(false)}>
                      <span className="text-xs font-bold">Start here</span>
                    </button>
                    <button type="button" onClick={() => setTrim([trim[0], clamp(time, trim[0] + 1, srcDur)])} className={chipCls(false)}>
                      <span className="text-xs font-bold">End here</span>
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => setTrim([data.window[0], data.window[1]])}
                    className="inline-flex items-center gap-1.5 text-xs text-slate-300 hover:text-slate-300 font-semibold cursor-pointer"
                  >
                    <RotateCcw className="w-3 h-3" /> Back to the clip as it was
                  </button>
                  <p className="text-xs text-slate-500">Space plays and pauses. Texts, pictures and sounds keep their place in the clip when you trim.</p>
                </div>
              )}

              {tool === 'texts' && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-base sign-type text-white">Texts</h3>
                    <button type="button" onClick={() => addText()} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold cursor-pointer">
                      <Plus className="w-3.5 h-3.5" /> Add text
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {TEXT_PRESETS.map((p) => (
                      <button key={p.label} type="button" onClick={() => addText(p.patch)} className={chipCls(false)}>
                        <span className="text-xs font-bold">{p.label}</span>
                      </button>
                    ))}
                  </div>
                  {selText ? (
                    <div className="space-y-3 border-t border-slate-800 pt-4">
                      <textarea value={selText.text} onChange={(e) => updText(selText.id, { text: e.target.value })} rows={2} maxLength={200} className={`${inputCls} resize-none text-sm`} />
                      <label className="block space-y-1">
                        <span className="text-xs text-slate-400">Font</span>
                        <select value={selText.font} onChange={(e) => updText(selText.id, { font: e.target.value })} className={inputCls}>
                          {data.fonts.map((f) => (
                            <option key={f.id} value={f.id}>
                              {f.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <Slider label="Size" value={selText.size} min={24} max={200} step={2} onChange={(v) => updText(selText.id, { size: v })} />
                      <Slider label="Outline" value={selText.outline} min={0} max={20} step={1} onChange={(v) => updText(selText.id, { outline: v })} />
                      <Slider label="Wrap width" value={selText.width} min={0.3} max={1} step={0.05} fmt={(v) => `${Math.round(v * 100)}%`} onChange={(v) => updText(selText.id, { width: v })} />
                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-300">
                        <label className="flex items-center gap-1.5">
                          <input type="color" value={selText.color.slice(0, 7)} onChange={(e) => updText(selText.id, { color: e.target.value })} className="w-7 h-7 rounded-xl bg-transparent cursor-pointer" />
                          Text
                        </label>
                        <label className="flex items-center gap-1.5">
                          <input type="color" value={selText.outline_color.slice(0, 7)} onChange={(e) => updText(selText.id, { outline_color: e.target.value })} className="w-7 h-7 rounded-xl bg-transparent cursor-pointer" />
                          Outline
                        </label>
                        <label className="flex items-center gap-1.5">
                          <input type="checkbox" checked={Boolean(selText.bg)} onChange={(e) => updText(selText.id, { bg: e.target.checked ? '#000000CC' : '' })} className="accent-[var(--sign)]" />
                          Box
                        </label>
                        {selText.bg && (
                          <input type="color" value={selText.bg.slice(0, 7)} onChange={(e) => updText(selText.id, { bg: `${e.target.value}DD` })} className="w-7 h-7 rounded-xl bg-transparent cursor-pointer" />
                        )}
                      </div>
                      <div className="grid grid-cols-3 gap-2">
                        {(['left', 'center', 'right'] as const).map((a) => (
                          <button key={a} type="button" onClick={() => updText(selText.id, { align: a })} className={`${chipCls(selText.align === a)} text-center text-xs font-bold capitalize`}>
                            {a}
                          </button>
                        ))}
                      </div>
                      <Toggle on={selText.anim === 'pop'} onClick={() => updText(selText.id, { anim: selText.anim === 'pop' ? 'none' : 'pop' })} label="Pop in" hint="Slides up as it appears" />
                      <div className="grid grid-cols-2 gap-3">
                        <Num label="From (s)" value={selText.start} onChange={(v) => updText(selText.id, { start: clamp(v, 0, selText.end - 0.2) })} />
                        <Num label="To (s)" value={selText.end} onChange={(v) => updText(selText.id, { end: clamp(v, selText.start + 0.2, clipLen) })} />
                      </div>
                      <div className="flex gap-2">
                        <button type="button" onClick={() => addText({ ...selText, id: uid(), y: clamp(selText.y + 0.06, 0, 1) })} className="flex-1 inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 cursor-pointer">
                          <Copy className="w-3.5 h-3.5" /> Duplicate
                        </button>
                        <button type="button" onClick={() => removeLayer(selText.id)} className="flex-1 inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-800 hover:bg-rose-500/20 hover:text-rose-300 text-xs font-semibold text-slate-200 cursor-pointer">
                          <Trash2 className="w-3.5 h-3.5" /> Delete
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">Add a text, then drag it on the video to place it and on the Texts track to time it.</p>
                  )}
                </div>
              )}

              {tool === 'style' && (
                <div className="space-y-5">
                  {data.reel && (
                    <Toggle
                      on={Boolean(style.reel_format)}
                      onClick={() => setStyle((s) => ({ ...s, reel_format: !s.reel_format }))}
                      label="Reel format"
                      hint="Facecam + gameplay, word-by-word captions and the hook caption. Off: your layout and caption style below"
                    />
                  )}
                  <div className="space-y-2">
                    <h3 className="text-base sign-type text-white">Layout</h3>
                    {crop && <p className="text-xs text-amber-300">Your own crop is on (Crop), so the layout is not used.</p>}
                    <div className="grid grid-cols-2 gap-2">
                      {TEMPLATE_REGISTRY.filter((t) => t.id !== 'auto').map((t) => (
                        <button key={t.id} type="button" onClick={() => setStyle((s) => ({ ...s, template: t.id, reel_format: false }))} className={`${chipCls(style.template === t.id && !style.reel_format)} space-y-1.5`}>
                          <div className="h-16 rounded-xl overflow-hidden pointer-events-none">{t.preview}</div>
                          <span className="flex items-center justify-between gap-1 text-xs font-bold">
                            <span className="truncate">{t.name}</span>
                            {style.template === t.id && <Check className="w-3 h-3 text-slate-300 shrink-0" />}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="space-y-2">
                    <h3 className="text-base sign-type text-white">Caption style</h3>
                    <div className="grid grid-cols-2 gap-2">
                      {SUBTITLE_REGISTRY.map((s) => (
                        <button key={s.id} type="button" onClick={() => setStyle((st) => ({ ...st, subtitle_style: s.id, reel_format: false }))} className={`${chipCls(style.subtitle_style === s.id && !style.reel_format)} text-xs font-bold truncate`} style={{ fontFamily: SUBTITLE_FONTS[s.id] }}>
                          {s.name}
                        </button>
                      ))}
                    </div>
                    <div className="flex flex-wrap items-center gap-3 text-xs text-slate-300 pt-1">
                      <label className="flex items-center gap-1.5">
                        <input type="color" value={String(style.text_color || '#FFFFFF')} onChange={(e) => setStyle((s) => ({ ...s, text_color: e.target.value }))} className="w-7 h-7 rounded-xl bg-transparent cursor-pointer" />
                        Text
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input type="color" value={String(style.highlight_color || '#FFE600')} onChange={(e) => setStyle((s) => ({ ...s, highlight_color: e.target.value }))} className="w-7 h-7 rounded-xl bg-transparent cursor-pointer" />
                        Spoken word
                      </label>
                      <button type="button" onClick={() => setStyle((s) => ({ ...s, text_color: '', highlight_color: '' }))} className="text-slate-300 hover:text-slate-300 font-semibold cursor-pointer">
                        Style&apos;s own
                      </button>
                    </div>
                  </div>
                  <div className="space-y-2">
                    <h3 className="text-base sign-type text-white flex items-center justify-between">
                      Caption words
                      {wordsEdited && (
                        <button
                          type="button"
                          onClick={() => {
                            setWords(data.auto_words);
                            setWordsEdited(false);
                          }}
                          className="text-xs text-slate-300 hover:text-slate-300 font-semibold cursor-pointer"
                        >
                          Undo my edits
                        </button>
                      )}
                    </h3>
                    <p className="text-xs text-slate-500">Fix a misheard word: edit the line. Click a line to jump there.</p>
                    <div className="space-y-1.5 max-h-80 overflow-y-auto pr-1">
                      {phraseList.map((p, i) =>
                        p.end < trim[0] || p.start > trim[1] ? null : (
                          <div key={`${p.i0}-${p.start}`} className={`flex gap-2 items-center rounded-xl ${selPhrase === i ? 'ring-1 ring-[var(--sign)]' : ''}`}>
                            <button type="button" onClick={() => { seek(p.start); setSelPhrase(i); }} className="text-xs font-mono text-slate-500 hover:text-slate-300 w-10 shrink-0 cursor-pointer">
                              {(p.start - trim[0]).toFixed(1)}
                            </button>
                            <input
                              defaultValue={p.text}
                              key={p.text}
                              onFocus={() => setSelPhrase(i)}
                              onBlur={(e) => e.target.value.trim() !== p.text && editPhrase(i, e.target.value.trim())}
                              onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
                              className={`${inputCls} py-1.5`}
                            />
                          </div>
                        ),
                      )}
                    </div>
                  </div>
                </div>
              )}

              {tool === 'music' && (
                <div className="space-y-4">
                  <h3 className="text-base sign-type text-white">Background music</h3>
                  <Toggle on={Boolean(style.bg_music)} onClick={() => setStyle((s) => ({ ...s, bg_music: !s.bg_music }))} label="Music under the clip" hint="Quieter while someone talks" />
                  {Boolean(style.bg_music) && (
                    <>
                      <Slider label="Volume" value={musicVolume} min={0.05} max={0.8} step={0.05} fmt={(v) => `${Math.round(v * 100)}%`} onChange={setMusicVolume} />
                      <div className="grid grid-cols-2 gap-2">
                        {[{ id: 'auto', label: 'Auto (fits the clip)' }, ...data.music_moods].map((m) => (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() => {
                              setStyle((s) => ({ ...s, music_mood: m.id }));
                              if (m.id !== 'auto') hear(`${apiBase}/api/previews/music/${m.id}`, `m-${m.id}`);
                            }}
                            className={`${chipCls(style.music_mood === m.id)} text-xs font-bold flex items-center justify-between gap-1`}
                          >
                            <span className="truncate">{m.label}</span>
                            {m.id !== 'auto' && (audioPlaying === `m-${m.id}` ? <Square className="w-2.5 h-2.5 shrink-0" /> : <Play className="w-2.5 h-2.5 opacity-60 shrink-0" />)}
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )}

              {tool === 'sounds' && (
                <div className="space-y-4">
                  <h3 className="text-base sign-type text-white">Sound effects</h3>
                  <p className="text-xs text-slate-400">
                    Click ▶ to hear one, + to drop it at the playhead ({tClip.toFixed(1)} s). Drag it on the Sounds track to move it.
                  </p>
                  <div className="grid grid-cols-2 gap-2">
                    {data.sfx_kinds.map((kind) => (
                      <div key={kind} className="flex items-center gap-1 rounded-xl border border-slate-800 bg-slate-950/40 pl-2">
                        <button type="button" onClick={() => hear(`${apiBase}/api/previews/sfx/${kind}`, `s-${kind}`)} className="p-1 text-slate-400 hover:text-white cursor-pointer" aria-label={`Hear ${kind}`}>
                          {audioPlaying === `s-${kind}` ? <Square className="w-3 h-3" /> : <Play className="w-3 h-3" />}
                        </button>
                        <span className="flex-1 text-xs font-semibold text-slate-200 truncate">{SFX_LABEL[kind] || kind}</span>
                        <button type="button" onClick={() => addSound(kind)} className="p-2 text-slate-300 hover:text-slate-300 cursor-pointer" aria-label={`Add ${kind}`}>
                          <Plus className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                  {selSound && (
                    <div className="space-y-3 border-t border-slate-800 pt-4">
                      <p className="text-xs font-bold text-white">{SFX_LABEL[selSound.kind] || selSound.kind}</p>
                      <Num label="At (s)" value={selSound.at} onChange={(v) => updSound(selSound.id, { at: clamp(v, 0, clipLen - 0.1) })} />
                      <Slider label="Volume" value={selSound.volume} min={0.1} max={1.5} step={0.05} fmt={(v) => `${Math.round(v * 100)}%`} onChange={(v) => updSound(selSound.id, { volume: v })} />
                      <button type="button" onClick={() => removeLayer(selSound.id)} className="w-full inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-800 hover:bg-rose-500/20 hover:text-rose-300 text-xs font-semibold text-slate-200 cursor-pointer">
                        <Trash2 className="w-3.5 h-3.5" /> Remove sound
                      </button>
                    </div>
                  )}
                  {sounds.length === 0 && <p className="text-xs text-slate-500">No sound effects yet: the clip gets only the ones you add here.</p>}
                </div>
              )}

              {tool === 'effects' && (
                <div className="space-y-3">
                  <h3 className="text-base sign-type text-white">Effects</h3>
                  <Toggle on={Boolean(style.hook_teaser)} onClick={() => setStyle((s) => ({ ...s, hook_teaser: !s.hook_teaser }))} label="Open with the best moment" hint="A 1.2 s teaser of the loudest moment goes first" />
                  <Toggle on={Boolean(style.enable_progress_bar)} onClick={() => setStyle((s) => ({ ...s, enable_progress_bar: !s.enable_progress_bar }))} label="Progress bar" hint="A bar filling along the bottom" />
                  <Toggle on={Boolean(style.remove_silence)} onClick={() => setStyle((s) => ({ ...s, remove_silence: !s.remove_silence }))} label="Remove dead air" hint="Cuts pauses; texts and sounds may land a bit earlier" />
                  <Toggle on={Boolean(style.profanity_censor)} onClick={() => setStyle((s) => ({ ...s, profanity_censor: !s.profanity_censor }))} label="Censor swearing" hint="Bleep and mask bad words" />
                  <button
                    type="button"
                    onClick={() => setStyle((s) => ({ ...s, template: 'zoom_punch' }))}
                    className={`${chipCls(style.template === 'zoom_punch')} w-full text-xs font-bold`}
                  >
                    Zoom punch-ins on loud moments (layout)
                  </button>
                  {pictures.length + texts.length > 0 && (
                    <p className="text-xs text-slate-500">Texts and pictures can pop in: select one and turn on Pop in.</p>
                  )}
                </div>
              )}

              {tool === 'crop' && (
                <div className="space-y-4">
                  <h3 className="text-base sign-type text-white">Crop</h3>
                  <Toggle
                    on={Boolean(crop)}
                    onClick={() => setCrop(crop ? null : cropFor(maxCropW * 0.8))}
                    label="My own frame"
                    hint="Pick the exact 9:16 part of the video to show"
                  />
                  {crop ? (
                    <>
                      <Slider
                        label="Zoom"
                        value={Number((maxCropW / crop.w).toFixed(2))}
                        min={1}
                        max={3}
                        step={0.05}
                        fmt={(v) => `${v.toFixed(2)}x`}
                        onChange={(z) => {
                          const n = cropFor(maxCropW / z);
                          const cx = crop.x + crop.w / 2;
                          const cy = crop.y + crop.h / 2;
                          setCrop({ ...n, x: clamp(cx - n.w / 2, 0, 1 - n.w), y: clamp(cy - n.h / 2, 0, 1 - n.h) });
                        }}
                      />
                      <p className="text-xs text-slate-400">Drag the video in the preview to move the frame.</p>
                    </>
                  ) : (
                    <div className="space-y-2">
                      <p className="text-xs text-slate-400">Off: the layout (Style) decides the framing. Facecam layouts look for the webcam here:</p>
                      <select value={String(style.facecam_position || 'auto')} onChange={(e) => setStyle((s) => ({ ...s, facecam_position: e.target.value }))} className={inputCls}>
                        <option value="auto">Find the facecam</option>
                        <option value="top_left">Top left</option>
                        <option value="top_right">Top right</option>
                        <option value="bottom_left">Bottom left</option>
                        <option value="bottom_right">Bottom right</option>
                      </select>
                    </div>
                  )}
                </div>
              )}

              {tool === 'picture' && (
                <div className="space-y-4">
                  <h3 className="text-base sign-type text-white">Pictures</h3>
                  <label className="flex items-center justify-center gap-2 px-4 py-6 rounded-xl border border-dashed border-slate-700 hover:border-[var(--sign)] text-xs text-slate-300 cursor-pointer">
                    {uploading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Upload className="w-4 h-4" />}
                    {uploading ? 'Uploading...' : 'Add a picture (PNG, JPG, WEBP, GIF)'}
                    <input type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && void uploadPicture(e.target.files[0])} />
                  </label>
                  <p className="text-xs text-slate-500">Memes, logos, stickers. PNGs with a see-through background work best.</p>
                  {selPic && (
                    <div className="space-y-3 border-t border-slate-800 pt-4">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={`${apiBase}${selPic.url}`} alt="" className="h-20 rounded-xl object-contain bg-slate-950" />
                      <Slider label="Size" value={selPic.w} min={0.05} max={1} step={0.01} fmt={(v) => `${Math.round(v * 100)}%`} onChange={(v) => updPic(selPic.id, { w: v })} />
                      <Slider label="Opacity" value={selPic.opacity} min={0.1} max={1} step={0.05} fmt={(v) => `${Math.round(v * 100)}%`} onChange={(v) => updPic(selPic.id, { opacity: v })} />
                      <div className="grid grid-cols-2 gap-3">
                        <Num label="From (s)" value={selPic.start} onChange={(v) => updPic(selPic.id, { start: clamp(v, 0, selPic.end - 0.2) })} />
                        <Num label="To (s)" value={selPic.end} onChange={(v) => updPic(selPic.id, { end: clamp(v, selPic.start + 0.2, clipLen) })} />
                      </div>
                      <button type="button" onClick={() => removeLayer(selPic.id)} className="w-full inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-slate-800 hover:bg-rose-500/20 hover:text-rose-300 text-xs font-semibold text-slate-200 cursor-pointer">
                        <Trash2 className="w-3.5 h-3.5" /> Remove picture
                      </button>
                    </div>
                  )}
                </div>
              )}
            </aside>

            {/* Stage */}
            <main className="flex-1 min-w-0 flex flex-col items-center justify-center gap-3 p-6 overflow-hidden" onPointerDown={() => setSelected(null)}>
              <div
                ref={stageRef}
                className="relative bg-black rounded-xl overflow-hidden shadow-2xl ring-1 ring-slate-800"
                style={{ height: 'min(100%, 62vh)', aspectRatio: '9 / 16' }}
              >
                <video
                  ref={videoRef}
                  onError={() => notify('error', 'This video could not be played', MEDIA_HELP)}
                  src={`${apiBase}${data.source_url}`}
                  playsInline
                  preload="auto"
                  crossOrigin="anonymous"
                  onLoadedMetadata={(e) => {
                    const v = e.target as HTMLVideoElement;
                    setVidSize([v.videoWidth || 1920, v.videoHeight || 1080]);
                    v.currentTime = trim[0];
                  }}
                  onPointerDown={(e) => {
                    if (crop) startDrag('crop-move', undefined, [crop.x, crop.y])(e);
                  }}
                  style={vStyle}
                  className={crop ? 'cursor-move' : ''}
                />
                {/* captions preview */}
                {curPhrase && (
                  <div
                    className="absolute left-0 right-0 text-center pointer-events-none px-4"
                    style={{ top: `${(SUBTITLE_REGISTRY.find((s) => s.id === style.subtitle_style)?.id === 'streamer_phrase' ? 0.42 : 0.68) * 100}%` }}
                  >
                    <span style={{ fontFamily: SUBTITLE_FONTS[String(style.subtitle_style)] || 'Impact', fontSize: 64 * k, lineHeight: 1.15, color: capColor, WebkitTextStroke: `${Math.max(1, 5 * k)}px black`, paintOrder: 'stroke fill' }} className="font-black uppercase">
                      {words.slice(curPhrase.i0, curPhrase.i1 + 1).map((w, i) => (
                        <span key={i} style={{ color: time >= w.start && time <= w.end + 0.05 ? hiColor : undefined }}>
                          {w.word.trim()}{' '}
                        </span>
                      ))}
                    </span>
                  </div>
                )}
                {/* pictures and texts */}
                {[...pictures.map((p) => ({ type: 'pic' as const, l: p })), ...texts.map((t) => ({ type: 'text' as const, l: t }))]
                  .sort((a, b) => a.l.z - b.l.z)
                  .map(({ type, l }) => {
                    const visible = tClip >= l.start && tClip <= l.end;
                    const isSel = selected === l.id;
                    if (!visible && !isSel) return null;
                    if (type === 'pic') {
                      const p = l as PictureLayer;
                      return (
                        <div
                          key={p.id}
                          onPointerDown={startDrag('stage-pic', p.id, [p.x, p.y])}
                          className={`absolute cursor-move ${isSel ? 'ring-2 ring-[var(--sign)]' : ''} ${visible ? '' : 'opacity-30'}`}
                          style={{ left: p.x * stageW, top: p.y * stageH, width: p.w * stageW, transform: 'translate(-50%, -50%)', opacity: visible ? p.opacity : 0.3 }}
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img src={`${apiBase}${p.url}`} alt="" draggable={false} className="w-full h-auto pointer-events-none" />
                          {isSel && (
                            <span onPointerDown={startDrag('pic-size', p.id, [p.w])} className="absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-full bg-violet-500 ring-2 ring-white cursor-nwse-resize" />
                          )}
                        </div>
                      );
                    }
                    const t = l as TextLayer;
                    return (
                      <div
                        key={t.id}
                        onPointerDown={startDrag('stage-text', t.id, [t.x, t.y])}
                        className={`absolute cursor-move whitespace-pre-wrap ${isSel ? 'ring-2 ring-[var(--sign)] ring-offset-2 ring-offset-transparent' : ''} ${visible ? '' : 'opacity-30'}`}
                        style={{
                          left: t.x * stageW,
                          top: t.y * stageH,
                          transform: 'translate(-50%, -50%)',
                          maxWidth: t.width * stageW,
                          width: 'max-content',
                          textAlign: t.align,
                          fontFamily: fontCss(t.font),
                          fontSize: t.size * k,
                          lineHeight: 1.2,
                          color: t.color,
                          WebkitTextStroke: t.outline ? `${Math.max(0.5, t.outline * k * 1.4)}px ${t.outline_color}` : undefined,
                          paintOrder: 'stroke fill',
                          background: t.bg || undefined,
                          padding: t.bg ? `${t.size * 0.35 * k}px` : undefined,
                          borderRadius: t.bg ? `${t.size * 0.3 * k}px` : undefined,
                        }}
                      >
                        {t.text}
                      </div>
                    );
                  })}
              </div>
              <div className="flex items-center gap-3 text-xs">
                <button type="button" onClick={togglePlay} className="w-9 h-9 rounded-xl bg-violet-600 hover:bg-violet-700 text-white flex items-center justify-center cursor-pointer" aria-label={playing ? 'Pause' : 'Play'}>
                  {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                </button>
                <span className="font-mono text-slate-300">
                  {fmtTime(clamp(tClip, 0, clipLen))} / {fmtTime(clipLen)}
                </span>
                <span className="text-slate-500 hidden lg:inline">
                  Preview of your layers on the footage. The layout ({TEMPLATE_REGISTRY.find((t) => t.id === style.template)?.name || String(style.template)}) and the real captions are drawn when you render.
                </span>
              </div>
            </main>
          </div>

          {/* Tracks */}
          <div className="shrink-0 border-t border-slate-800 bg-slate-900/70 px-6 py-3 select-none">
            <div className="flex gap-3">
              <div className="w-20 shrink-0 space-y-1.5 pt-5 text-xs font-bold text-slate-400">
                {['Video', 'Captions', 'Texts', 'Pictures', 'Music', 'Sounds'].map((l) => (
                  <div key={l} className="h-8 flex items-center">
                    {l}
                  </div>
                ))}
              </div>
              <div ref={tracksRef} className="relative flex-1 min-w-0">
                {/* ruler */}
                <div
                  className="relative h-4 mb-1 cursor-pointer"
                  onPointerDown={(e) => {
                    const r = tracksRef.current?.getBoundingClientRect();
                    if (!r) return;
                    const t = ((e.clientX - r.left) / r.width) * srcDur;
                    seek(t);
                    startDrag('seek', undefined, [t])(e);
                  }}
                >
                  {Array.from({ length: Math.floor(srcDur / 5) + 1 }, (_, i) => i * 5).map((s) => (
                    <span key={s} className="absolute top-0 text-[9px] font-mono text-slate-500 -translate-x-1/2" style={{ left: pctS(s) }}>
                      {fmtTime(s, false)}
                    </span>
                  ))}
                </div>
                <div className="space-y-1.5">
                  {/* Video */}
                  <div className="relative h-8 rounded-xl overflow-hidden bg-slate-950 border border-slate-800">
                    <div className="absolute inset-0 flex pointer-events-none">
                      {film.map((f, i) => (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img key={i} src={f} alt="" className="h-full flex-1 min-w-0 object-cover opacity-60" draggable={false} />
                      ))}
                    </div>
                    <div className="absolute inset-y-0 left-0 bg-slate-950/80" style={{ width: pctS(trim[0]) }} />
                    <div className="absolute inset-y-0 right-0 bg-slate-950/80" style={{ left: pctS(trim[1]) }} />
                    <div className="absolute inset-y-0 border border-dashed border-cyan-300/50 rounded-xl pointer-events-none" style={{ left: pctS(data.window[0]), width: `calc(${pctS(data.window[1])} - ${pctS(data.window[0])})` }} />
                    <div onPointerDown={startDrag('trim-move', undefined, [...trim])} className="absolute inset-y-0 border-y-2 border-[var(--sign)] cursor-grab" style={{ left: pctS(trim[0]), width: `calc(${pctS(trim[1])} - ${pctS(trim[0])})` }} />
                    {(['trim-start', 'trim-end'] as const).map((kd) => (
                      <div key={kd} onPointerDown={startDrag(kd, undefined, [...trim])} className="absolute inset-y-0 w-3 -ml-1.5 bg-violet-500 hover:bg-violet-400 rounded-xl cursor-ew-resize flex items-center justify-center" style={{ left: pctS(kd === 'trim-start' ? trim[0] : trim[1]) }}>
                        <span className="w-0.5 h-4 bg-white/80 rounded-xl" />
                      </div>
                    ))}
                  </div>
                  {/* Captions */}
                  <div className="relative h-8 rounded-xl bg-slate-950 border border-slate-800 overflow-hidden">
                    {phraseList.map((p, i) => (
                      <button
                        key={`${p.i0}-${p.start}`}
                        type="button"
                        onClick={() => {
                          seek(p.start);
                          setSelPhrase(i);
                          setTool('style');
                        }}
                        title={p.text}
                        className={`absolute inset-y-1 rounded-xl px-1 text-[9px] text-left truncate cursor-pointer ${
                          p.end < trim[0] || p.start > trim[1] ? 'bg-slate-800/50 text-slate-600' : selPhrase === i ? 'bg-violet-500 text-white' : 'bg-cyan-500 text-white hover:bg-cyan-400'
                        }`}
                        style={{ left: pctS(p.start), width: `max(2px, calc(${pctS(p.end)} - ${pctS(p.start)} - 1px))` }}
                      >
                        {p.text}
                      </button>
                    ))}
                  </div>
                  {/* Texts & Pictures */}
                  {(['text', 'pic'] as const).map((kind) => (
                    <div key={kind} className="relative h-8 rounded-xl bg-slate-950 border border-slate-800 overflow-hidden">
                      <div className="absolute inset-y-0 border-x border-slate-700/60 pointer-events-none" style={{ left: pctS(trim[0]), width: `calc(${pctS(trim[1])} - ${pctS(trim[0])})` }} />
                      {(kind === 'text' ? texts : pictures).map((l) => (
                        <div
                          key={l.id}
                          onPointerDown={startDrag('block-move', l.id, [l.start, l.end])}
                          className={`absolute inset-y-1 rounded-xl text-[9px] font-semibold px-2 truncate cursor-grab ${
                            selected === l.id ? 'bg-fuchsia-500 text-white ring-1 ring-white' : kind === 'text' ? 'bg-[var(--sign)]/50 text-fuchsia-50' : 'bg-amber-500/50 text-amber-50'
                          }`}
                          style={{ left: pctC(l.start), width: `calc(${pctC(l.end)} - ${pctC(l.start)})` }}
                        >
                          {'text' in l ? (l as TextLayer).text : 'Picture'}
                          <span onPointerDown={startDrag('block-start', l.id, [l.start, l.end])} className="absolute left-0 inset-y-0 w-2 cursor-ew-resize" />
                          <span onPointerDown={startDrag('block-end', l.id, [l.start, l.end])} className="absolute right-0 inset-y-0 w-2 cursor-ew-resize" />
                        </div>
                      ))}
                    </div>
                  ))}
                  {/* Music */}
                  <div className="relative h-8 rounded-xl bg-slate-950 border border-slate-800 overflow-hidden">
                    {Boolean(style.bg_music) && (
                      <button type="button" onClick={() => setTool('music')} className="absolute inset-y-1 rounded-xl bg-emerald-500/40 text-[9px] font-semibold text-emerald-50 px-2 text-left truncate cursor-pointer" style={{ left: pctS(trim[0]), width: `calc(${pctS(trim[1])} - ${pctS(trim[0])})` }}>
                        ♪ {style.music_mood === 'auto' ? 'Auto music' : data.music_moods.find((m) => m.id === style.music_mood)?.label} · {Math.round(musicVolume * 100)}%
                      </button>
                    )}
                  </div>
                  {/* Sounds */}
                  <div className="relative h-8 rounded-xl bg-slate-950 border border-slate-800 overflow-hidden">
                    {sounds.map((s) => (
                      <div
                        key={s.id}
                        onPointerDown={(e) => {
                          setTool('sounds');
                          startDrag('sound', s.id, [s.at])(e);
                        }}
                        title={`${SFX_LABEL[s.kind] || s.kind} at ${s.at.toFixed(1)} s`}
                        className={`absolute top-1 bottom-1 -ml-1 px-1.5 rounded-xl text-[9px] font-bold flex items-center cursor-grab whitespace-nowrap ${
                          selected === s.id ? 'bg-sky-400 text-slate-950' : 'bg-sky-500/50 text-sky-50'
                        }`}
                        style={{ left: pctC(s.at) }}
                      >
                        {SFX_LABEL[s.kind] || s.kind}
                      </div>
                    ))}
                  </div>
                </div>
                {/* playhead */}
                <div className="absolute top-0 bottom-0 w-0.5 bg-white pointer-events-none" style={{ left: pctS(time) }} />
              </div>
            </div>
          </div>
        </>
      )}
    </motion.div>
  );
}
