from typing import Optional, Union, List, Dict, Any
from pydantic import BaseModel, Field, model_validator


class ProcessRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, description="Client session identifier for deduplication")
    url: Optional[str] = Field(default=None, description="YouTube, Twitch, or Kick video URL")
    video_url: Optional[str] = Field(default=None, description="Alternative alias for video URL")
    file_id: Optional[str] = Field(default=None, description="Uploaded file identifier")
    file_path: Optional[str] = Field(default=None, description="Local disk path to video file")
    chat_log_path: Optional[str] = Field(default=None, description="Optional local path or uploaded file for Twitch/YouTube chat log")
    chat_file_id: Optional[str] = Field(default=None, description="Uploaded chat log file identifier")
    clip_count: int = Field(default=3, ge=1, le=50, description="Target number of short clips")
    duration: Union[int, str] = Field(default=60, description="Target duration per clip in seconds")
    min_duration: Optional[float] = Field(default=None, ge=5, le=180, description="Shortest clip (s). With max_duration, each clip's length is chosen per clip inside the range")
    vod_start: Optional[Union[float, str]] = Field(default=None, description="Past stream / long video: start clipping here (seconds or h:mm:ss)")
    vod_end: Optional[Union[float, str]] = Field(default=None, description="Past stream / long video: stop here (seconds or h:mm:ss); empty = to the end")
    use_chat_replay: bool = Field(default=True, description="Past YouTube live stream: find moments from its chat replay")
    max_duration: Optional[float] = Field(default=None, ge=5, le=180, description="Longest clip (s)")
    template: str = Field(
        default="auto",
        description="Layout template: 'auto' (smart auto choice), 'auto_crop', 'blurred_bg', etc."
    )
    template_id: Optional[str] = Field(
        default=None,
        description="Alternative alias for template"
    )
    subtitle_style: str = Field(
        default="hormozi",
        description="Subtitle style: 'hormozi', 'minimalist', or 'bold_neon'"
    )
    subtitle_style_id: Optional[str] = Field(
        default=None,
        description="Alternative alias for subtitle_style"
    )
    templates: Optional[List[str]] = Field(
        default=None,
        description="Template pool: one id = always that layout; several = best fit per clip; ['auto'] = best fit from all adaptive layouts"
    )
    subtitle_styles: Optional[List[str]] = Field(
        default=None,
        description="Subtitle style pool: one id = always that style; several = best fit per clip; ['auto'] = best fit from all styles"
    )

    @model_validator(mode="before")
    @classmethod
    def resolve_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("template") and data.get("template_id"):
                data["template"] = data["template_id"]
            if not data.get("subtitle_style") and data.get("subtitle_style_id"):
                data["subtitle_style"] = data["subtitle_style_id"]
        return data
    font_size: int = Field(default=24, ge=10, le=120, description="Subtitle font size")
    text_color: Optional[str] = Field(
        default="#FFFFFF",
        description="Hex code for primary subtitle text color (e.g. #FFFFFF)"
    )
    highlight_color: Optional[str] = Field(
        default="#FFE600",
        description="Hex code for active subtitle highlight color (e.g. #FFE600)"
    )
    use_ollama: bool = Field(default=True, description="Whether to leverage local Ollama for highlights")
    enable_face_tracking: bool = Field(default=True, description="Active speaker face tracking via OpenCV/MediaPipe")
    remove_silence: bool = Field(default=True, description="Remove dead air gaps >0.8s and filler words")
    enable_progress_bar: bool = Field(default=False, description="Overlay animated bottom progress bar")
    progress_bar_color: Optional[str] = Field(default="#2E7D32", description="Hex color for animated progress bar")
    hook_title: Optional[str] = Field(default=None, description="Viral hook title for Top Title Bar or clip header")
    cta_text: Optional[str] = Field(default="FOLLOW FOR MORE", description="Bottom call-to-action banner text")
    pip_corner: str = Field(default="bottom_right", description="Corner for PiP layout: 'bottom_right', 'bottom_left', 'top_right', 'top_left'")
    facecam_position: str = Field(
        default="auto",
        description="Where the streamer's facecam is in the source: 'auto' (detect) or 'top_left' / 'top_right' / 'bottom_left' / 'bottom_right'"
    )
    facecam_ratio: float = Field(default=0.40, ge=0.2, le=0.6, description="Ratio for facecam in gameplay layout (default 0.40)")
    bg_music: bool = Field(default=False, description="Toggle background music with auto-ducking")
    bg_music_path: Optional[str] = Field(default=None, description="Background music audio file path")
    sfx_cuts: bool = Field(default=False, description="Add whoosh/pop sound effects on cut boundaries")
    music_mood: str = Field(default="auto", description="Music style: auto (fits each clip) or hype/gaming/suspense/chill/funny/epic/edm/calm/peaceful/satisfying/dreamy/acoustic/piano")
    sfx_level: str = Field(default="normal", description="How many sound effects: light / normal / lots")
    live_reactions: bool = Field(default=True, description="Live streams: also clip the streamer's own reactions (shouts, laughs, 'no way!'), not only chat spikes")
    profanity_censor: bool = Field(default=False, description="Censor detected profanities in subtitles and audio")
    ai_upscale: bool = Field(default=True, description="Sharpen small webcams in facecam layouts with AI (Real-ESRGAN)")
    reel_format: bool = Field(default=True, description="Stream reel format: 50/50 facecam/gameplay, 'Bro ... 😭' hook caption, word-by-word subtitles, punch-in + boom on the peak, -14 LUFS, title + hashtags")
    reel_agent: bool = Field(default=True, description="Run the Reels Editing Agent automatically to add peak-synced SFX, hook overlays, and pacing polish")
    moments_text: Optional[str] = Field(default=None, description="Clip-worthy moments, one per line: '1:02:30 the crash', '12:00-12:45', or words said in it")
    moment_screenshots: Optional[List[Dict[str, Any]]] = Field(default=None, description="Screenshots of clip-worthy moments: [{screenshot_id, time (optional hint), note}]; found in the video by frame matching")
    only_my_moments: bool = Field(default=False, description="Clip only the moments given above (no automatic highlights)")
    campaign_id: Optional[str] = Field(default=None, description="Clipping campaign (Campaigns page) whose rules the clips follow: length, watermark, hashtags, platforms")
    caption_language: str = Field(default="auto", description="auto (Hindi/Hinglish speech -> Hinglish captions in Latin letters), english, or hinglish")
    hook_teaser: bool = Field(default=True, description="Open each clip with a 1.2 s teaser of its biggest moment (hook in the first second)")
    watermark_path: Optional[str] = Field(default=None, description="Logo/watermark image file path")
    custom_font_path: Optional[str] = Field(default=None, description="Custom font file path")
    ai_provider: Optional[str] = Field(
        default=None,
        description="External AI provider: 'gemini', 'openai', 'anthropic', 'groq' or None for local heuristics"
    )
    api_key: Optional[str] = Field(
        default=None,
        description="Secret API key for the selected external AI provider"
    )
    max_quality: Optional[str] = Field(
        default="1080p",
        description="Max download quality: '720p', '1080p', or 'Best' (default '1080p')"
    )
    cookies_from_browser: Optional[str] = Field(
        default="none",
        description="Browser from which to load authentication cookies (e.g. 'firefox', 'none' to disable)"
    )
    cookies_file: Optional[str] = Field(
        default=None,
        description="Path to a Netscape-format cookies.txt file (used before browser cookies)"
    )


class ClipSettings(BaseModel):
    clip_count: int = Field(default=3, ge=1, le=50, description="Target number of short clips")
    duration: Union[int, str] = Field(default=60, description="Target duration per clip in seconds")
    template: str = Field(default="auto_crop", description="Layout template id")
    subtitle_style: str = Field(default="hormozi", description="Subtitle style id")
    font_size: int = Field(default=24, ge=10, le=120, description="Subtitle font size")
    text_color: Optional[str] = Field(default="#FFFFFF", description="Primary text color hex")
    highlight_color: Optional[str] = Field(default="#2E7D32", description="Active word highlight color hex")
    enable_face_tracking: bool = Field(default=True)
    remove_silence: bool = Field(default=True)
    enable_progress_bar: bool = Field(default=False)
    hook_title: Optional[str] = Field(default=None)
    cta_text: Optional[str] = Field(default="FOLLOW FOR MORE")
    pip_corner: str = Field(default="bottom_right")
    facecam_ratio: float = Field(default=0.40)
    bg_music: bool = Field(default=False)
    sfx_cuts: bool = Field(default=False)
    profanity_censor: bool = Field(default=False)
    max_quality: Optional[str] = Field(default="1080p")
    cookies_from_browser: Optional[str] = Field(default="none")
    cookies_file: Optional[str] = Field(default=None)


class ClipInfo(BaseModel):
    id: str
    title: str
    duration: float
    highlight_score: float
    transcript: str
    video_url: str
    download_url: str
    template: str
    subtitle_style: str
    tokens_used: int = Field(default=0, description="Simulated SaaS tokens consumed for this clip")
    source: str = Field(default="ai_highlight", description="'ai_highlight' or 'chat_reaction'")
    stream_time: Optional[str] = Field(default=None, description="Live clips: when the chat spike happened (H:MM:SS into the recording)")
    chat_spike: Optional[Dict[str, Any]] = Field(default=None, description="Live clips: why chat counted as a spike")
    style_reason: Optional[str] = Field(default=None, description="Why this clip got its template/style when several were ticked or Auto")
    low_quality_warning: Optional[str] = Field(default=None, description="Set when the source was below 720p")
    post_title: Optional[str] = Field(default=None, description="Ready-to-post title (suspense hook)")
    post_description: Optional[str] = Field(default=None, description="Ready-to-post description with hashtags")
    hashtags: Optional[List[str]] = Field(default=None, description="Hashtags for the post")
    hook_caption: Optional[str] = Field(default=None, description="Reel format: the hook caption burned into the clip")
    alt_hooks: Optional[List[str]] = Field(default=None, description="Reel format: 3 alternative hook captions")
    thumbnail_text: Optional[str] = Field(default=None, description="Big words on the thumbnail")
    thumbnail_url: Optional[str] = Field(default=None, description="Thumbnail image URL (1080x1920 JPG)")
    campaign: Optional[Dict[str, Any]] = Field(default=None, description="Clipping campaign this clip was made for: title, link, required hashtags and a rules checklist")
    agent_notes: Optional[List[str]] = Field(default=None, description="Summary of Reels Editing Agent polish applied to this clip")


class ReelsAgentRequest(BaseModel):
    instruction: str = Field(default="", description="Natural-language edit instruction or empty for 1-click Auto-Edit")
    state: Dict[str, Any] = Field(default_factory=dict, description="Current Studio draft state")
    history: List[Dict[str, str]] = Field(default_factory=list, description="Recent Studio agent chat turns")
    ai_provider: Optional[str] = Field(default=None, description="AI provider override: gemini, openai, anthropic, groq, ollama")
    api_key: Optional[str] = Field(default=None, description="API key for the selected AI provider")


class JobStatusResponse(BaseModel):
    job_id: str
    status: str = Field(
        description="Current state: 'queued', 'extracting_audio', 'transcribing', 'detecting_highlights', 'rendering', 'completed', 'failed'"
    )
    progress: float = Field(default=0.0, ge=0.0, le=100.0, description="Overall progress percentage 0-100")
    stage: str = Field(default="queued", description="Human-readable stage description")
    clips: List[ClipInfo] = Field(default_factory=list, description="Generated short video clips")
    tokens_used: int = Field(default=0, description="Simulated SaaS tokens used for this job")
    tokens_remaining: int = Field(default=50000, description="Simulated SaaS tokens remaining")
    error: Optional[str] = Field(default=None, description="Error message if status is failed")
    error_message: Optional[str] = Field(default=None, description="Exact surfaced error string for frontend UI")
    live: Optional[Dict[str, Any]] = Field(default=None, description="Live sessions only: recording/chat/clip stats and an event log")


class UploadResponse(BaseModel):
    file_id: str
    file_path: str
    filename: str
    size_bytes: int


class RegisterPathRequest(BaseModel):
    file_path: str


class DownloadUrlRequest(BaseModel):
    url: str = Field(..., description="YouTube, Twitch, or Kick video URL")


class ProcessResponse(BaseModel):
    job_id: str
    tokens_used: Optional[int] = None
    tokens_remaining: Optional[int] = None


class TokenStatusResponse(BaseModel):
    tokens_remaining: int
    total_allocated: int
    tokens_used_total: int
    jobs_processed: int


class ReelsAnalysisRunRequest(BaseModel):
    post_ids: Optional[List[str]] = Field(default=None, description="Specific post_ids to analyze; None = all synced + samples/exports")
    download_missing: bool = Field(default=False, description="Official Graph API fallback download for own verified account when local file is missing")
    force: bool = Field(default=False, description="Re-analyze even if valid local analysis is already cached")
    model_size: str = Field(default="base", description="Local Whisper model size")


class RuleActionRequest(BaseModel):
    rule: Optional[str] = Field(default=None, description="Exact rule text to approve or reject")
    id: Optional[str] = Field(default=None, description="Rule id to approve or reject")

