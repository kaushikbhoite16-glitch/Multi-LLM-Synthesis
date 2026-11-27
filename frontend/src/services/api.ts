import axios from 'axios';
import {
  PipelineRunResponse,
  UserPreferences,
  ModelConfig,
  AnalyticsData,
  QueryAnalysis,
  User,
  AuthResponse,
  QuestionHistoryItem,
  AdminStats,
  AdminUserItem,
  ConversationTurn
} from '../types';

// Determine API Base URL dynamically:
// 1. If import.meta.env.VITE_API_BASE_URL is set, use it (ensuring no trailing slash and adding /api if needed)
// 2. In production (e.g. deployed on Vercel), default to the live Render backend: https://multi-llm-synthesis.onrender.com/api
// 3. In local development, default to '/api' to leverage Vite dev proxy
const getBaseUrl = (): string => {
  const envUrl = import.meta.env.VITE_API_BASE_URL;
  if (envUrl && typeof envUrl === 'string' && envUrl.trim()) {
    const trimmed = envUrl.trim().replace(/\/+$/, '');
    return trimmed.endsWith('/api') ? trimmed : `${trimmed}/api`;
  }
  if (import.meta.env.PROD) {
    return 'https://multi-llm-synthesis.onrender.com/api';
  }
  return '/api';
};

const API_BASE = getBaseUrl();

export const apiClient = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Attach JWT token from localStorage if available
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token');
  if (token && config.headers) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

export const apiService = {
  // Authentication
  async signUp(payload: { email: string; password: string; full_name?: string }): Promise<AuthResponse> {
    const res = await apiClient.post<AuthResponse>('/auth/signup', payload);
    if (res.data.access_token) {
      localStorage.setItem('access_token', res.data.access_token);
    }
    return res.data;
  },

  async login(payload: { email: string; password: string }): Promise<AuthResponse> {
    const res = await apiClient.post<AuthResponse>('/auth/login', payload);
    if (res.data.access_token) {
      localStorage.setItem('access_token', res.data.access_token);
    }
    return res.data;
  },

  async googleLogin(payload: { email?: string; full_name?: string; google_id?: string; credential?: string }): Promise<AuthResponse> {
    const res = await apiClient.post<AuthResponse>('/auth/google', payload);
    if (res.data.access_token) {
      localStorage.setItem('access_token', res.data.access_token);
    }
    return res.data;
  },

  async forgotPassword(email: string): Promise<{ message: string; reset_token?: string }> {
    const res = await apiClient.post('/auth/forgot-password', { email });
    return res.data;
  },

  async resetPassword(token: string, new_password: string): Promise<{ message: string }> {
    const res = await apiClient.post('/auth/reset-password', { token, new_password });
    return res.data;
  },

  async getMe(): Promise<User> {
    const res = await apiClient.get<User>('/auth/me');
    return res.data;
  },

  logout(): void {
    localStorage.removeItem('access_token');
  },

  // Question History
  async getHistory(search?: string): Promise<QuestionHistoryItem[]> {
    const params = search ? { search } : {};
    const res = await apiClient.get<QuestionHistoryItem[]>('/history', { params });
    return res.data;
  },

  async getHistoryDetail(queryId: number): Promise<PipelineRunResponse> {
    const res = await apiClient.get<PipelineRunResponse>(`/history/${queryId}`);
    return res.data;
  },

  async renameQuestion(queryId: number, title: string): Promise<{ status: string; id: number; title: string }> {
    const res = await apiClient.put(`/history/${queryId}/rename`, { title });
    return res.data;
  },

  async deleteQuestion(queryId: number): Promise<{ status: string; message: string }> {
    const res = await apiClient.delete(`/history/${queryId}`);
    return res.data;
  },

  // Core Pipeline Execution
  async runPipeline(payload: {
    query: string;
    models?: string[];
    evaluator_model?: string;
    synthesis_model?: string;
    preferences?: UserPreferences;
    scoring_mode?: string;
    execution_mode?: 'live' | 'simulation';
    conversation_history?: ConversationTurn[];
  }): Promise<PipelineRunResponse> {
    const res = await apiClient.post<PipelineRunResponse>('/run', payload);
    return res.data;
  },

  async analyzeQuery(query: string): Promise<QueryAnalysis> {
    const res = await apiClient.post<QueryAnalysis>('/query', { query });
    return res.data;
  },

  async getModels(): Promise<ModelConfig[]> {
    const res = await apiClient.get<ModelConfig[]>('/models');
    return res.data;
  },

  async updateModel(model: ModelConfig): Promise<ModelConfig> {
    const res = await apiClient.post<ModelConfig>('/models', model);
    return res.data;
  },

  async getAnalytics(): Promise<AnalyticsData> {
    const res = await apiClient.get<AnalyticsData>('/analytics');
    return res.data;
  },

  async getExperiments(): Promise<any[]> {
    const res = await apiClient.get<any[]>('/experiments');
    return res.data;
  },

  async getExperimentDetails(id: number): Promise<any> {
    const res = await apiClient.get<any>(`/experiments/${id}`);
    return res.data;
  },

  async submitHumanEvaluation(payload: {
    query_id: number;
    candidate_a_id: number;
    candidate_b_id: number;
    preferred_choice: string;
    relevance_score: number;
    correctness_score: number;
    clarity_score: number;
    completeness_score: number;
    preference_match_score: number;
    notes?: string;
  }): Promise<any> {
    const res = await apiClient.post('/human-eval', payload);
    return res.data;
  },

  getExportUrl(format: 'json' | 'csv'): string {
    return `${API_BASE}/export?format=${format}`;
  },

  // Administrator Endpoints
  async getAdminStats(): Promise<AdminStats> {
    const res = await apiClient.get<AdminStats>('/admin/stats');
    return res.data;
  },

  async getAdminUsers(search?: string): Promise<AdminUserItem[]> {
    const params = search ? { search } : {};
    const res = await apiClient.get<AdminUserItem[]>('/admin/users', { params });
    return res.data;
  },

  async toggleUserStatus(userId: number, isActive: boolean): Promise<{ message: string; user_id: number; is_active: boolean }> {
    const res = await apiClient.patch(`/admin/users/${userId}/status`, { is_active: isActive });
    return res.data;
  },

  // Hybrid RAG & Knowledge Base Endpoints
  async getRagStats(): Promise<any> {
    const res = await apiClient.get('/rag/stats');
    return res.data;
  },

  async getRagDocuments(): Promise<{ count: number; documents: any[] }> {
    const res = await apiClient.get('/rag/documents');
    return res.data;
  },

  async uploadRagDocument(formData: FormData): Promise<any> {
    const res = await apiClient.post('/rag/documents/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    });
    return res.data;
  },

  async deleteRagDocument(documentId: string): Promise<any> {
    const res = await apiClient.delete(`/rag/documents/${encodeURIComponent(documentId)}`);
    return res.data;
  },

  async searchAcademicPapers(query: string, providers?: string[], maxResultsPerProvider: number = 2): Promise<any> {
    const res = await apiClient.post('/rag/academic/search', {
      query,
      providers,
      max_results_per_provider: maxResultsPerProvider
    });
    return res.data;
  },

  async testRagRetrieval(query: string, sources?: string[], topK: number = 5): Promise<any> {
    const res = await apiClient.post('/rag/retrieve', {
      query,
      sources,
      top_k: topK
    });
    return res.data;
  },

  async pruneRagWebCache(): Promise<any> {
    const res = await apiClient.post('/rag/prune');
    return res.data;
  }
};

