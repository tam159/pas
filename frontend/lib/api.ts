/**
 * API client for backend communication
 */

import axios, { type AxiosInstance } from "axios";

// Types
export interface TierDefinition {
  tier_number: number;
  tier_name: string;
  title_examples: string;
  description: string;
  key_indicators: string;
}

export interface TierInfo {
  tier_1: TierDefinition;
  tier_2: TierDefinition;
  tier_3: TierDefinition;
  tier_4?: TierDefinition;
}

export interface JobResponse {
  id: string;
  status: "pending" | "processing" | "completed" | "failed";
  created_at: string;
  updated_at: string;
  csv_filename: string;
  total_candidates: number | null;
  tier_distribution: Record<string, number> | null;
  progress: Record<string, unknown>;
  error_message: string | null;
  result_filename: string | null;
}

export interface ProgressUpdate {
  job_id: string;
  status: string;
  percentage: number;
  stage: "rule_filtering" | "llm_classification" | "completed";
  processed: number;
  total: number;
  message?: string;
}

// Create axios instance
const apiClient: AxiosInstance = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000",
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

// API functions
export const api = {
  /**
   * Upload CSV and create classification job
   */
  async uploadJob(file: File, tierInfo: TierInfo): Promise<JobResponse> {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("tier_info", JSON.stringify(tierInfo));

    const response = await apiClient.post<JobResponse>("/api/jobs/upload", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });

    return response.data;
  },

  /**
   * Get job status
   */
  async getJobStatus(jobId: string): Promise<JobResponse> {
    const response = await apiClient.get<JobResponse>(`/api/jobs/${jobId}/status`);
    return response.data;
  },

  /**
   * Download results CSV
   */
  async downloadResults(jobId: string): Promise<Blob> {
    const response = await apiClient.get(`/api/jobs/${jobId}/download`, {
      responseType: "blob",
    });
    return response.data;
  },

  /**
   * List all jobs
   */
  async listJobs(skip: number = 0, limit: number = 10): Promise<JobResponse[]> {
    const response = await apiClient.get<JobResponse[]>("/api/jobs", {
      params: { skip, limit },
    });
    return response.data;
  },

  /**
   * Get progress stream URL (for EventSource)
   */
  getProgressStreamUrl(jobId: string): string {
    const baseUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    return `${baseUrl}/api/jobs/${jobId}/progress`;
  },
};

export default api;
