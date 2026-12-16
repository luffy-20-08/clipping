import React from 'react';
import { TemplateType, TemplateCategory, SubtitleStyle } from '@/types';

// ==============================================================================
// 1. Template Registry
// ==============================================================================

export interface TemplateDefinition {
  id: TemplateType;
  name: string;
  category: 'general' | 'gaming' | 'podcast' | 'reaction';
  tag: string;
  desc: string;
  preview: React.ReactNode;
}

export const TEMPLATE_REGISTRY: TemplateDefinition[] = [
  {
    id: 'auto',
    name: 'Smart Auto',
    category: 'general',
    tag: 'AI Recommended',
    desc: 'Detects what is on screen in each clip and picks the layout: gameplay with facecam, reacting to a video, video call, just chatting or gameplay only. Changes automatically during a stream.',
    preview: (
      <div className="w-full h-full bg-gradient-to-b from-indigo-950 via-slate-900 to-slate-950 flex flex-col items-center justify-center relative overflow-hidden group">
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-amber-500/15 via-transparent to-transparent" />
        <div className="relative w-20 h-28 border-2 border-amber-400/80 rounded-xl flex flex-col items-center justify-center shadow-[0_0_15px_rgba(255,230,0,0.25)] bg-slate-950/40 backdrop-blur-xs">
          <div className="w-7 h-7 rounded-full bg-amber-400/30 border border-amber-300 mb-1 flex items-center justify-center">
            <span className="text-xs">✨</span>
          </div>
          <span className="text-[10px] font-bold text-amber-300">AUTO</span>
          <span className="absolute -top-1 -left-1 w-2 h-2 border-t-2 border-l-2 border-amber-300" />
          <span className="absolute -top-1 -right-1 w-2 h-2 border-t-2 border-r-2 border-amber-300" />
          <span className="absolute -bottom-1 -left-1 w-2 h-2 border-b-2 border-l-2 border-amber-300" />
          <span className="absolute -bottom-1 -right-1 w-2 h-2 border-b-2 border-r-2 border-amber-300" />
        </div>
        <span className="absolute bottom-2 text-[9px] font-mono text-amber-300 font-bold tracking-wider">
          SMART CHOICE
        </span>
      </div>
    ),
  },
  {
    id: 'auto_crop',
    name: 'Full Screen Auto-Crop',
    category: 'general',
    tag: 'Portrait 9:16',
    desc: 'Portrait crop with active speaker face tracking and automatic center-framing fallback.',
    preview: (
      <div className="w-full h-full bg-gradient-to-b from-slate-900 to-slate-950 flex flex-col items-center justify-center relative overflow-hidden group">
        {/* Background silhouette */}
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-emerald-500/10 via-transparent to-transparent" />
        {/* Face tracking bounding reticle */}
        <div className="relative w-20 h-28 border-2 border-emerald-400/80 rounded-xl flex flex-col items-center justify-center shadow-[0_0_15px_rgba(46,125,50,0.3)] bg-emerald-950/20 backdrop-blur-xs">
          <div className="w-7 h-7 rounded-full bg-emerald-400/40 border border-emerald-300 mb-1 flex items-center justify-center">
            <div className="w-2.5 h-2.5 rounded-full bg-emerald-200" />
          </div>
          <div className="w-12 h-6 rounded-t-full bg-emerald-400/30 border-t border-emerald-300" />
          {/* Target crosshair markers */}
          <span className="absolute -top-1 -left-1 w-2 h-2 border-t-2 border-l-2 border-emerald-300" />
          <span className="absolute -top-1 -right-1 w-2 h-2 border-t-2 border-r-2 border-emerald-300" />
          <span className="absolute -bottom-1 -left-1 w-2 h-2 border-b-2 border-l-2 border-emerald-300" />
          <span className="absolute -bottom-1 -right-1 w-2 h-2 border-b-2 border-r-2 border-emerald-300" />
        </div>
        <span className="absolute bottom-2 text-[9px] font-mono text-emerald-400 font-bold tracking-wider">
          AI FACE TRACKING
        </span>
      </div>
    ),
  },
  {
    id: 'blurred_bg',
    name: 'Blurred Background',
    category: 'general',
    tag: 'Aesthetic Float',
    desc: '16:9 central video floating smoothly over an aesthetic, soft-blurred 9:16 background.',
    preview: (
      <div className="w-full h-full bg-slate-900 flex flex-col items-center justify-center relative overflow-hidden">
        {/* Blurred edges backdrop */}
        <div className="absolute inset-0 bg-gradient-to-br from-indigo-600/30 via-purple-600/30 to-pink-600/30 blur-md scale-110" />
        {/* Floating 16:9 center video frame */}
        <div className="relative z-10 w-28 h-16 bg-slate-950/90 border border-white/20 rounded-lg shadow-2xl flex items-center justify-center overflow-hidden">
          <div className="w-6 h-6 rounded-full bg-white/20 flex items-center justify-center">
            <div className="w-0 h-0 border-t-[4px] border-t-transparent border-l-[8px] border-l-white border-b-[4px] border-b-transparent ml-0.5" />
          </div>
          <div className="absolute bottom-1 left-2 right-2 h-1 bg-white/20 rounded-full overflow-hidden">
            <div className="w-1/2 h-full bg-emerald-400" />
          </div>
        </div>
        <span className="absolute bottom-2 text-[9px] font-mono text-slate-300 font-bold z-10">
          16:9 CENTER FLOAT
        </span>
      </div>
    ),
  },
  {
    id: 'split_screen',
    name: 'Split Screen (50/50)',
    category: 'reaction',
    tag: 'Dual Monitor',
    desc: 'Dual-camera 50/50 vertical layout for streamer reaction facecams and live events.',
    preview: (
      <div className="w-full h-full bg-slate-950 flex flex-col relative overflow-hidden divide-y-2 divide-cyan-500/80">
        {/* Top Camera */}
        <div className="flex-1 bg-slate-900/90 flex items-center justify-center relative">
          <span className="text-[9px] font-mono text-cyan-400 font-bold bg-cyan-950/70 px-2 py-0.5 rounded border border-cyan-500/30">
            STREAM / CAM 1
          </span>
        </div>
        {/* Bottom Camera */}
        <div className="flex-1 bg-slate-900/90 flex items-center justify-center relative">
          <span className="text-[9px] font-mono text-purple-400 font-bold bg-purple-950/70 px-2 py-0.5 rounded border border-purple-500/30">
            REACTION / CAM 2
          </span>
        </div>
      </div>
    ),
  },
  {
    id: 'stacked_podcast',
    name: 'Stacked Podcast',
    category: 'podcast',
    tag: 'Interview Stack',
    desc: 'Two speakers stacked on top and bottom, switching focus to the active conversational speaker.',
    preview: (
      <div className="w-full h-full bg-slate-950 flex flex-col relative overflow-hidden divide-y divide-slate-800">
        {/* Speaker 1 (Host) */}
        <div className="flex-1 bg-amber-950/20 flex flex-col items-center justify-center relative p-1">
          <div className="w-7 h-7 rounded-full bg-amber-500/30 border border-amber-400 flex items-center justify-center">
            <span className="text-[9px] font-bold text-amber-300">H</span>
          </div>
          <span className="text-[8px] font-mono text-amber-400 mt-1">HOST SPEAKER</span>
          {/* Audio soundwave indicator */}
          <div className="absolute right-2 flex items-end gap-0.5 h-3">
            <span className="w-0.5 h-3 bg-amber-400 animate-pulse" />
            <span className="w-0.5 h-2 bg-amber-400" />
            <span className="w-0.5 h-3 bg-amber-400" />
          </div>
        </div>
        {/* Speaker 2 (Guest) */}
        <div className="flex-1 bg-indigo-950/20 flex flex-col items-center justify-center relative p-1">
          <div className="w-7 h-7 rounded-full bg-indigo-500/30 border border-indigo-400 flex items-center justify-center">
            <span className="text-[9px] font-bold text-indigo-300">G</span>
          </div>
          <span className="text-[8px] font-mono text-indigo-400 mt-1">GUEST SPEAKER</span>
        </div>
      </div>
    ),
  },
  {
    id: 'gameplay_facecam',
    name: 'Facecam + Gameplay',
    category: 'gaming',
    tag: 'Facecam 40 / Game 60',
    desc: 'Your facecam on top (40%, adjustable with Facecam Height) and gameplay below (60%).',
    preview: (
      <div className="w-full h-full bg-neutral-950 flex flex-col relative overflow-hidden">
        {/* Top 40% Facecam */}
        <div className="h-[40%] bg-neutral-900 border-b border-[rgba(46,125,50,0.35)] flex items-center justify-center relative">
          <div className="w-16 h-10 border border-white/20 rounded-xl flex items-center justify-center bg-black/40">
            <span className="text-[8px] font-mono text-neutral-300">FACECAM (40%)</span>
          </div>
        </div>
        {/* Bottom 60% Gameplay */}
        <div className="h-[60%] bg-[rgba(46,125,50,0.12)] flex flex-col items-center justify-center relative">
          <span className="text-[9px] font-mono text-neutral-100 font-bold bg-neutral-900/80 px-2 py-0.5 rounded-xl">
            GAMEPLAY (60%)
          </span>
        </div>
      </div>
    ),
  },
  {
    id: 'pip',
    name: 'Picture-in-Picture',
    category: 'gaming',
    tag: 'PiP Badge',
    desc: 'Full-screen gameplay with a clean, rounded facecam badge floating in the corner.',
    preview: (
      <div className="w-full h-full bg-slate-900 flex items-center justify-center relative overflow-hidden">
        <span className="text-[9px] font-mono text-slate-500">FULLSCREEN GAMEPLAY</span>
        {/* Floating PiP badge */}
        <div className="absolute bottom-2 right-2 w-12 h-12 rounded-xl border-2 border-emerald-400 bg-slate-950 shadow-xl flex items-center justify-center overflow-hidden">
          <div className="w-4 h-4 rounded-full bg-emerald-500/30 flex items-center justify-center text-[7px] text-emerald-300 font-bold">
            CAM
          </div>
        </div>
      </div>
    ),
  },
  {
    id: 'zoom_punch',
    name: 'Zoom Punch-In',
    category: 'reaction',
    tag: 'Energy Punch',
    desc: 'Auto zoom-in snap on loud/high-energy punchlines with smooth ease-out transitions.',
    preview: (
      <div className="w-full h-full bg-slate-950 flex flex-col items-center justify-center relative overflow-hidden">
        {/* Concentric zoom rings */}
        <div className="w-24 h-24 rounded-full border border-pink-500/30 flex items-center justify-center animate-pulse">
          <div className="w-16 h-16 rounded-full border-2 border-pink-500/60 flex items-center justify-center">
            <div className="w-8 h-8 rounded-full bg-pink-500/20 border-2 border-pink-400 flex items-center justify-center text-[8px] font-bold text-pink-300">
              ZOOM
            </div>
          </div>
        </div>
        <span className="absolute bottom-2 text-[8px] font-mono text-pink-400 font-bold">
          AUDIO PEAK SNAP
        </span>
      </div>
    ),
  },
  {
    id: 'speaker_tracking',
    name: 'Speaker Tracking',
    category: 'podcast',
    tag: 'Smooth Pan',
    desc: 'Smooth horizontal AI pan following the active face across the studio.',
    preview: (
      <div className="w-full h-full bg-slate-950 flex flex-col items-center justify-center relative overflow-hidden">
        {/* Horizontal motion track */}
        <div className="w-28 h-1 bg-slate-800 rounded-full relative flex items-center">
          <div className="w-10 h-10 rounded-lg border-2 border-cyan-400 bg-cyan-950/40 absolute left-8 flex items-center justify-center shadow-[0_0_10px_rgba(34,211,238,0.4)]">
            <div className="w-3 h-3 rounded-full bg-cyan-300" />
          </div>
        </div>
        <span className="absolute bottom-2 text-[8px] font-mono text-cyan-400 font-bold">
          DYNAMIC HORIZONTAL PAN
        </span>
      </div>
    ),
  },
  {
    id: 'top_title_bar',
    name: 'Top Title Bar',
    category: 'general',
    tag: 'Hook & CTA',
    desc: 'Centered video frame with editable viral hook title on top and CTA banner on bottom.',
    preview: (
      <div className="w-full h-full bg-slate-950 flex flex-col justify-between p-1.5 relative overflow-hidden">
        {/* Top Title Banner */}
        <div className="w-full bg-slate-800/90 border border-slate-700 rounded py-1 text-center">
          <span className="text-[8px] font-bold text-white tracking-wide">WAIT FOR IT...</span>
        </div>
        {/* Center Video Area */}
        <div className="flex-1 my-1 bg-slate-900 rounded border border-slate-800 flex items-center justify-center">
          <div className="w-4 h-4 rounded-full bg-white/20" />
        </div>
        {/* Bottom CTA Banner */}
        <div className="w-full bg-yellow-500/20 border border-yellow-500/40 rounded py-0.5 text-center">
          <span className="text-[7px] font-bold text-yellow-300 uppercase">FOLLOW FOR MORE</span>
        </div>
      </div>
    ),
  },
  {
    id: 'cinematic_bars',
    name: 'Cinematic Bars',
    category: 'general',
    tag: '2.35:1 Anamorphic',
    desc: 'Clean letterbox bars with centered video for high-production storytelling.',
    preview: (
      <div className="w-full h-full bg-black flex flex-col justify-between py-5 relative overflow-hidden">
        {/* Top Letterbox */}
        <div className="h-4 bg-black border-b border-white/10" />
        {/* Centered Cinema Frame */}
        <div className="flex-1 bg-gradient-to-r from-blue-950 via-slate-900 to-blue-950 flex items-center justify-center border-y border-white/20">
          <span className="text-[8px] font-mono text-slate-300 tracking-widest uppercase">
            2.35:1 CINEMA
          </span>
        </div>
        {/* Bottom Letterbox */}
        <div className="h-4 bg-black border-t border-white/10" />
      </div>
    ),
  },
  {
    id: 'progress_bar',
    name: 'Progress Bar Overlay',
    category: 'general',
    tag: 'Retention Bar',
    desc: 'Thin animated progress line at the bottom indicating remaining clip duration.',
    preview: (
      <div className="w-full h-full bg-slate-900 flex flex-col justify-between relative overflow-hidden">
        <div className="flex-1 flex items-center justify-center">
          <span className="text-[9px] font-mono text-slate-400">9:16 VERTICAL VIDEO</span>
        </div>
        {/* Bottom Progress Bar */}
        <div className="w-full h-2 bg-slate-950">
          <div className="w-2/3 h-full bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]" />
        </div>
      </div>
    ),
  },
  {
    id: 'reaction_stack',
    name: 'Reaction',
    category: 'reaction',
    tag: 'Facecam + Video',
    desc: 'For reacting to YouTube, Netflix or any video: your facecam on top, the video you are watching below, shown whole (not cropped).',
    preview: (
      <div className="w-full h-full bg-neutral-950 flex flex-col relative overflow-hidden">
        <div className="h-[40%] bg-neutral-900 border-b border-[rgba(46,125,50,0.35)] flex items-center justify-center">
          <span className="text-[8px] font-mono text-neutral-300 border border-white/20 rounded-xl px-2 py-1 bg-black/40">FACECAM</span>
        </div>
        <div className="h-[60%] bg-neutral-800/60 flex items-center justify-center">
          <div className="w-[86%] h-[52%] rounded-xl bg-black/70 border border-white/10 flex items-center justify-center">
            <span className="text-[8px] font-mono text-neutral-200">VIDEO YOU WATCH ▶</span>
          </div>
        </div>
      </div>
    ),
  },
  {
    id: 'squad',
    name: 'Squad Cams',
    category: 'reaction',
    tag: 'All Cams + Game',
    desc: 'Several people on camera playing or watching together: every webcam in a grid on top, the game or video below.',
    preview: (
      <div className="w-full h-full bg-neutral-950 flex flex-col relative overflow-hidden">
        <div className="h-[40%] grid grid-cols-3 gap-px bg-neutral-800 border-b border-[rgba(46,125,50,0.35)]">
          {['CAM 1', 'CAM 2', 'CAM 3'].map((c) => (
            <div key={c} className="bg-neutral-900 flex items-center justify-center">
              <span className="text-[7px] font-mono text-neutral-300">{c}</span>
            </div>
          ))}
        </div>
        <div className="h-[60%] bg-[rgba(46,125,50,0.12)] flex items-center justify-center">
          <span className="text-[8px] font-mono text-neutral-200">GAME / VIDEO</span>
        </div>
      </div>
    ),
  },
  {
    id: 'multi_cam',
    name: 'Video Call',
    category: 'reaction',
    tag: '2-6 Webcams',
    desc: 'For Discord / Zoom / OME.TV calls: every person on camera gets their own panel (stacked, or a grid for 4-6 people).',
    preview: (
      <div className="w-full h-full bg-neutral-950 flex flex-col relative overflow-hidden">
        <div className="h-1/2 bg-neutral-900 border-b border-[rgba(46,125,50,0.35)] flex items-center justify-center">
          <span className="text-[8px] font-mono text-neutral-300">PERSON 1</span>
        </div>
        <div className="h-1/2 bg-[rgba(46,125,50,0.12)] flex items-center justify-center">
          <span className="text-[8px] font-mono text-neutral-300">PERSON 2</span>
        </div>
      </div>
    ),
  },
];

// ==============================================================================
// 2. Subtitle Style Registry
// ==============================================================================

export interface SubtitleDefinition {
  id: SubtitleStyle;
  name: string;
  badge: string;
  desc: string;
  previewText: React.ReactNode;
}

export const SUBTITLE_REGISTRY: SubtitleDefinition[] = [
  {
    id: 'hormozi',
    name: 'Hormozi Classic',
    badge: 'Viral Standard',
    desc: 'Word-by-word yellow highlight with dynamic high-retention timing.',
    previewText: (
      <div className="text-center font-black tracking-wider text-xs sm:text-sm text-white uppercase drop-shadow-[0_2px_4px_rgba(0,0,0,0.9)]">
        THIS IS <span className="text-yellow-400 bg-yellow-400/20 px-1 py-0.5 rounded border border-yellow-400/40">INSANE</span> VALUE
      </div>
    ),
  },
  {
    id: 'beast_mode',
    name: 'Beast Mode',
    badge: 'Heavy Stroke',
    desc: 'Bold uppercase stroke (Outline=3) with active word scale popping.',
    previewText: (
      <div className="text-center font-black tracking-widest text-xs sm:text-sm text-white uppercase drop-shadow-[0_3px_0_rgba(0,0,0,1)]">
        UNLEASH <span className="text-yellow-300 scale-110 inline-block font-extrabold">BEAST</span> MODE
      </div>
    ),
  },
  {
    id: 'educational_pill',
    name: 'Educational Pill',
    badge: 'Opaque Box',
    desc: 'Clean sans-serif with semi-transparent rounded pill box and pastel active words.',
    previewText: (
      <div className="px-3 py-1 rounded-full bg-black/70 border border-white/20 text-xs font-medium text-white shadow-md inline-block">
        Learn with <span className="text-emerald-400 font-bold">clarity &amp; focus</span>
      </div>
    ),
  },
  {
    id: 'dimmed_karaoke',
    name: 'Dimmed Karaoke',
    badge: 'Translucent Grey',
    desc: 'Translucent grey unspoken text with fully opaque active focus word.',
    previewText: (
      <div className="text-center font-bold text-xs uppercase tracking-wide">
        <span className="text-slate-500">NEXT UP IS </span>
        <span className="text-white font-extrabold underline decoration-emerald-400">THE REACTION</span>
      </div>
    ),
  },
  {
    id: 'karaoke_glow',
    name: 'Karaoke Glow',
    badge: 'Neon Aura',
    desc: 'Active word glows with a bright cyan neon outline & drop aura.',
    previewText: (
      <div className="text-center font-extrabold text-xs sm:text-sm uppercase tracking-wide text-white">
        FEEL THE <span className="text-cyan-300 drop-shadow-[0_0_12px_rgba(34,211,238,0.9)]">ELECTRIC GLOW</span>
      </div>
    ),
  },
  {
    id: 'typewriter',
    name: 'Typewriter',
    badge: 'Monospace Box',
    desc: 'Monospace font with letter-by-letter reveal cadence over a dark backdrop.',
    previewText: (
      <div className="font-mono bg-slate-900/90 px-3 py-1 rounded border border-emerald-500/30 text-xs text-emerald-400 inline-block">
        &gt; typing.viral.hook_
      </div>
    ),
  },
  {
    id: 'comic_pop',
    name: 'Comic Pop',
    badge: 'Bouncy Colorful',
    desc: 'Bouncy colorful words with thick black stroke and dynamic scale-pop.',
    previewText: (
      <div className="text-center font-black tracking-wider text-xs sm:text-sm uppercase drop-shadow-[0_3px_0_rgba(0,0,0,1)]">
        <span className="text-amber-400 scale-110 inline-block">BOOM!</span> <span className="text-white">HE DID IT!</span>
      </div>
    ),
  },
  {
    id: 'retro_yellow',
    name: 'Retro Yellow',
    badge: 'Hard Shadow',
    desc: 'Classic vintage yellow text with hard black shadow and no blur (90s VHS look).',
    previewText: (
      <div className="text-center font-black text-xs sm:text-sm text-yellow-400 drop-shadow-[3px_3px_0_rgba(0,0,0,1)] uppercase">
        VINTAGE RETRO TAPE
      </div>
    ),
  },
  {
    id: 'gradient_pop',
    name: 'Gradient Pop',
    badge: 'Color Shift',
    desc: 'Active word shifts between vivid highlight colors with smooth scale-pop.',
    previewText: (
      <div className="text-center font-black text-xs sm:text-sm uppercase">
        <span className="bg-gradient-to-r from-emerald-400 via-teal-300 to-amber-300 bg-clip-text text-transparent">
          VIBRANT COLOR POP
        </span>
      </div>
    ),
  },
  {
    id: 'emoji_auto',
    name: 'Emoji Auto',
    badge: 'Smart Emojis',
    desc: 'Auto-detects hype keywords and displays expressive emojis (🔥, 💰, 😂, 💀, 🤯, ⚡) next to words.',
    previewText: (
      <div className="text-center font-extrabold text-xs text-white uppercase">
        THAT WAS LIT 🔥 UNREAL 🤯
      </div>
    ),
  },
  {
    id: 'one_word',
    name: 'One Word at a Time',
    badge: 'Ultra Punchy',
    desc: 'Single big centered punchy word flashing in sync at center screen.',
    previewText: (
      <div className="text-center font-black text-sm text-yellow-400 uppercase tracking-normal drop-shadow-[0_2px_4px_rgba(0,0,0,0.9)]">
        UNSTOPPABLE
      </div>
    ),
  },
  {
    id: 'sentence_box',
    name: 'Sentence Box',
    badge: 'Full Sentence',
    desc: 'Full-sentence caption enclosed in a modern rounded opaque box at the bottom.',
    previewText: (
      <div className="bg-slate-950/85 border border-slate-700/80 px-3 py-1.5 rounded-lg text-center text-[11px] text-slate-100 shadow-md">
        The entire live broadcast changed right here.
      </div>
    ),
  },
  {
    id: 'minimalist',
    name: 'Minimalist Clean',
    badge: 'Aesthetic',
    desc: 'Clean modern sans-serif typography with subtle drop shadow.',
    previewText: (
      <div className="text-center font-medium text-xs text-slate-200">
        Simplicity is the ultimate sophistication.
      </div>
    ),
  },
  {
    id: 'bold_neon',
    name: 'Bold Neon',
    badge: 'Cyberpunk',
    desc: 'High-contrast glowing text with cyan aura and magenta outline for gaming clips.',
    previewText: (
      <div className="text-center font-black text-xs uppercase text-cyan-300 drop-shadow-[0_0_8px_rgba(236,72,153,0.8)]">
        CYBER <span className="text-pink-500">OVERDRIVE</span>
      </div>
    ),
  },
  {
    id: 'streamer_phrase',
    name: 'Streamer Phrases',
    badge: 'Reel Style',
    desc: 'Whole phrases that fill in yellow as they are spoken, placed just under the facecam like gaming reels.',
    previewText: (
      <div className="text-center font-bold text-xs text-white drop-shadow-[0_2px_3px_rgba(0,0,0,0.95)]">
        <span className="text-yellow-300">Look at this,</span> guys!
      </div>
    ),
  },
];

/**
 * Each subtitle style's own colors (mirrors base_color / highlight_color in
 * backend/pipeline/subtitle_generator.py STYLE_CONFIGS). The color pickers show these until the
 * user changes one; only custom picks are sent to the backend, so styles keep their own look.
 */
/**
 * Font of each caption style. Mirrors font_name in backend STYLE_CONFIGS
 * (pipeline/subtitle_generator.py); the second name is the fallback used when the first is missing.
 */
export const SUBTITLE_FONTS: Record<string, string> = {
  hormozi: "'Montserrat Black', 'Franklin Gothic Heavy', sans-serif",
  beast_mode: "'Luckiest Guy', Impact, sans-serif",
  educational_pill: "'Poppins ExtraBold', 'Trebuchet MS', sans-serif",
  dimmed_karaoke: "'Archivo Black', 'Gill Sans MT', sans-serif",
  karaoke_glow: "Audiowide, 'Segoe UI Black', sans-serif",
  typewriter: "'Special Elite', 'Courier New', monospace",
  comic_pop: "Bangers, 'Showcard Gothic', sans-serif",
  retro_yellow: "Righteous, 'Cooper Black', sans-serif",
  gradient_pop: "'Lilita One', 'Berlin Sans FB Demi', sans-serif",
  emoji_auto: "'Titan One', 'Arial Rounded MT Bold', sans-serif",
  one_word: "Anton, 'Gill Sans Ultra Bold', sans-serif",
  sentence_box: "'Paytone One', 'Segoe UI Semibold', sans-serif",
  minimalist: "'Bebas Neue', 'Century Gothic', sans-serif",
  bold_neon: "Bungee, 'Eras Bold ITC', sans-serif",
  streamer_phrase: "'Poppins ExtraBold', 'Segoe UI Semibold', sans-serif",
};

/** Caption display fonts served by the backend (GET /api/fonts/<file>, from storage/assets/fonts). */
export const CAPTION_FONT_FILES: Record<string, string> = {
  'Montserrat Black': 'Montserrat-900.ttf',
  'Luckiest Guy': 'LuckiestGuy-400.ttf',
  'Poppins ExtraBold': 'Poppins-800.ttf',
  'Archivo Black': 'ArchivoBlack-400.ttf',
  Audiowide: 'Audiowide-400.ttf',
  'Special Elite': 'SpecialElite-400.ttf',
  Bangers: 'Bangers-400.ttf',
  Righteous: 'Righteous-400.ttf',
  'Lilita One': 'LilitaOne-400.ttf',
  'Titan One': 'TitanOne-400.ttf',
  Anton: 'Anton-400.ttf',
  'Paytone One': 'PaytoneOne-400.ttf',
  'Bebas Neue': 'BebasNeue-400.ttf',
  Bungee: 'Bungee-400.ttf',
};

export const captionFontFaces = (apiBase: string) =>
  Object.entries(CAPTION_FONT_FILES)
    .map(([family, file]) => `@font-face{font-family:'${family}';src:url('${apiBase}/api/fonts/${file}') format('truetype');font-display:swap;}`)
    .join('');

/** Short font name shown on each caption card. */
export const fontLabel = (id: string) => (SUBTITLE_FONTS[id] || '').split(',')[0].replace(/'/g, '');

export const SUBTITLE_STYLE_COLORS: Record<string, { text: string; highlight: string }> = {
  hormozi: { text: '#FFFFFF', highlight: '#FFE600' },
  beast_mode: { text: '#FFFFFF', highlight: '#00FF55' },
  educational_pill: { text: '#FFFFFF', highlight: '#8BEA78' },
  dimmed_karaoke: { text: '#808080', highlight: '#00D2FF' },
  karaoke_glow: { text: '#FFFFFF', highlight: '#00F5FF' },
  typewriter: { text: '#FFFFFF', highlight: '#33FF33' },
  comic_pop: { text: '#FFFFFF', highlight: '#FFD000' },
  retro_yellow: { text: '#FFFFFF', highlight: '#FFE000' },
  gradient_pop: { text: '#FFFFFF', highlight: '#FF2A85' },
  emoji_auto: { text: '#FFFFFF', highlight: '#FF5722' },
  one_word: { text: '#FFFFFF', highlight: '#FFE600' },
  sentence_box: { text: '#FFFFFF', highlight: '#FFD200' },
  minimalist: { text: '#FFFFFF', highlight: '#E0D030' },
  bold_neon: { text: '#FFFF00', highlight: '#00FFFF' },
  streamer_phrase: { text: '#FFFFFF', highlight: '#FFE342' },
};
