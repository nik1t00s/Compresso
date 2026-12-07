export interface MediaFile {
  path: string;
  name: string;
  kind: "image" | "video";
  size: number;
}
export interface Inspect {
  files: MediaFile[];
  warnings: string[];
}
export interface VideoSettings {
  mode: "fast" | "balanced" | "small" | "custom";
  codec: "H.264" | "H.265";
  preset: string;
  resolution: string;
  crf: number;
  keep_audio: boolean;
  limit_mb: number;
}
export interface ImageSettings {
  quality: number;
  max_dimension: number;
  convert_to_jpg: boolean;
  keep_metadata: boolean;
}
export interface JobItem extends MediaFile {
  status: "queued" | "running" | "success" | "error" | "cancelled";
  progress: number;
  output: string | null;
  error: string;
  before?: number;
  after?: number;
  saved_percent?: number;
}
export interface Job {
  revision: number;
  id: string;
  status: "running" | "cancelling" | "completed" | "cancelled";
  progress: number;
  output_directory: string;
  items: JobItem[];
  logs: string[];
}
export interface Health {
  ffmpeg: boolean;
  ffprobe: boolean;
  pillow: string;
  bundled: boolean;
}
export interface Preferences {
  output: string;
  theme: "light" | "dark";
}
export interface Api {
  takeImports(): Promise<Inspect>;
  onImports(
    callback: (value: { count: number; error?: string }) => void,
  ): () => void;
  bootstrap(): Promise<{
    preferences: Preferences;
    health: Health;
    job: Job | null;
  }>;
  preferences(patch: Partial<Preferences>): Promise<Preferences>;
  pickFiles(): Promise<Inspect>;
  pickFolder(): Promise<Inspect>;
  inspect(paths: string[]): Promise<Inspect>;
  pathForFile(file: File): string;
  pickOutput(): Promise<string | null>;
  start(params: {
    paths: string[];
    output: string;
    video: VideoSettings;
    image: ImageSettings;
  }): Promise<Job>;
  cancel(): Promise<boolean>;
  snapshot(): Promise<Job | null>;
  reveal(file: string): Promise<boolean>;
  openOutput(): Promise<boolean>;
  onJob(callback: (job: Job) => void): () => void;
  onError(callback: (error: string) => void): () => void;
}
declare global {
  interface Window {
    compresso?: Api;
  }
}
