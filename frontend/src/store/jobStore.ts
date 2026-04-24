import { create } from "zustand";

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface PipelineStep {
  kind: string;
  url: string;
  label: string;
}

export interface RunInfo {
  run_id: string;
  status: JobStatus;
  progress?: number;
  artifact_url?: string;
  model_id: string;
  pipeline_steps?: PipelineStep[];
}

export interface JobInfo {
  job_id: string;
  status: JobStatus;
  source_url?: string;
  runs: RunInfo[];
  warnings?: string[];
  scale_factor?: number;
  track_used?: string;
}

interface JobStore {
  currentJob: JobInfo | null;
  setJob: (job: JobInfo) => void;
  updateJob: (partial: Partial<JobInfo>) => void;
  reset: () => void;
}

export const useJobStore = create<JobStore>((set) => ({
  currentJob: null,
  setJob: (job) => set({ currentJob: job }),
  updateJob: (partial) =>
    set((state) => ({
      currentJob: state.currentJob
        ? { ...state.currentJob, ...partial }
        : null,
    })),
  reset: () => set({ currentJob: null }),
}));
