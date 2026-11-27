export interface ConversationTurn {
  role: 'user' | 'assistant';
  content: string;
}

export interface UserPreferences {
  relevance_weight: number;
  correctness_weight: number;
  completeness_weight: number;
  clarity_weight: number;
  consistency_weight: number;
  preference_match_weight: number;
  conciseness_weight: number;
  technical_depth_weight: number;
  creativity_weight: number;

  cost_weight: number;
  token_weight: number;
  latency_weight: number;

  max_cost: number;
  max_tokens: number;
  max_latency_ms: number;

  scoring_mode: 'quality-first' | 'balanced' | 'cost-aware' | 'user-customized';
}

export interface QueryAnalysis {
  query_type: string;
  domain: string;
  difficulty: string;
  expected_style: string;
  recommended_criteria: string[];
  recommended_weights?: Record<string, number>;
}

export interface NormalizedResponse {
  response_id: number;
  model: string;
  provider: string;
  response_text: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost: number;
  latency_ms: number;
  status: string;
  generation_id?: string;
  error_message?: string;
  is_fallback?: boolean;
  execution_mode?: string;
}

export interface EvaluationResult {
  response_id: number;
  model: string;
  evaluator_model: string;
  relevance: number;
  correctness: number;
  completeness: number;
  clarity: number;
  consistency: number;
  preference_match: number;
  conciseness: number;
  technical_depth: number;
  overall_score: number;
  reasoning: string;
  criteria_breakdown?: Record<string, number>;
}

export interface RankedResponse {
  rank: number;
  response_id: number;
  model: string;
  provider: string;
  response_text: string;
  overall_score: number;
  quality_score: number;
  resource_penalty: number;
  cost: number;
  tokens: number;
  latency_ms: number;
  criteria_scores: Record<string, number>;
  reasoning: string;
  evidence_score?: number;
  verified_claims?: any[];
  citations?: string[];
}


export interface ConflictItem {
  claim_a: string;
  model_a: string;
  claim_b: string;
  model_b: string;
  description: string;
  severity: 'low' | 'medium' | 'high';
}

export interface ConflictAnalysis {
  topic: string;
  shared_information: string[];
  unique_information: Record<string, string[]>;
  contradictions: ConflictItem[];
  potential_uncertainty: string[];
  consensus_level: string;
}

export interface SynthesisResult {
  query_id: number;
  synthesis_model: string;
  context: string;
  final_response: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost: number;
  latency_ms: number;
  status: string;
  citations?: any[];
  verified_claims?: any[];
  factuality_score?: number;
}

export interface FinalEvaluationResult {
  evaluator_model: string;
  relevance: number;
  correctness: number;
  completeness: number;
  clarity: number;
  consistency: number;
  preference_match: number;
  conciseness: number;
  technical_depth: number;
  overall_score: number;
  reasoning: string;
  best_candidate_model: string;
  best_candidate_score: number;
  improvement_pct: number;
}

export interface EvidenceChunk {
  citation_id: string;
  citation_index: number;
  chunk_id: string;
  title: string;
  text: string;
  source_type: string;
  url?: string;
  relevance_score: number;
  author?: string;
  year?: string | number;
}

export interface RagDocument {
  id: string;
  title: string;
  source_type: string;
  source_url?: string;
  retrieved_at?: string;
  status: string;
  chunk_count: number;
}

export interface RagStats {
  status: string;
  embedding_model: string;
  collections: Record<string, number>;
  dynamic_web_expiration_hours: number;
  rrf_k: number;
}

export interface PipelineRunResponse {
  query_id: number;
  query_text: string;
  analysis: QueryAnalysis;
  candidate_responses: NormalizedResponse[];
  evaluations: EvaluationResult[];
  ranking: RankedResponse[];
  conflicts: ConflictAnalysis;
  structured_context: string;
  synthesis: SynthesisResult;
  final_evaluation: FinalEvaluationResult;
  total_pipeline_tokens: number;
  total_pipeline_cost: number;
  total_pipeline_latency_ms: number;
  is_mock: boolean;
  execution_mode?: 'live' | 'partial' | 'simulation' | 'error';
  api_notice?: string;
  app_version?: string;
  environment?: string;
  trace_id?: string;
  retrieved_evidence?: EvidenceChunk[];
  rag_sources_used?: string[];
}


export interface User {
  id: number;
  email?: string;
  full_name?: string;
  role?: string;
  is_active: boolean;
  created_at?: string;
}

export interface AdminUserItem {
  id: number;
  email: string | null;
  full_name: string | null;
  role: string;
  is_active: boolean;
  created_at: string | null;
  query_count: number;
}

export interface AdminStats {
  total_users: number;
  total_queries: number;
  live_queries: number;
  simulation_queries: number;
  total_tokens: number;
  total_cost: number;
  recent_activity: Array<{
    id: number;
    title: string;
    execution_mode: string;
    created_at: string;
    user_id: number | null;
  }>;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface QuestionHistoryItem {
  id: number;
  title?: string;
  query_text: string;
  domain?: string;
  difficulty?: string;
  execution_mode: 'live' | 'simulation';
  created_at: string;
  updated_at?: string;
  total_cost: number;
  total_tokens: number;
  synthesized_preview?: string;
  synthesized_score?: number;
  candidate_count: number;
}

export interface ModelConfig {
  id: string;
  name: string;
  provider: string;
  role: 'candidate' | 'evaluator' | 'synthesizer';
  enabled: boolean;
  max_tokens: number;
  temperature: number;
  cost_per_1k_input: number;
  cost_per_1k_output: number;
}

export interface AnalyticsData {
  kpis: {
    total_queries: number;
    total_model_calls: number;
    total_tokens: number;
    total_cost: number;
    average_latency_ms: number;
    average_candidate_quality: number;
    average_synthesized_quality: number;
    synthesis_improvement_pct: number;
  };
  per_model: Array<{
    model: string;
    provider: string;
    calls: number;
    avg_quality: number;
    avg_tokens: number;
    avg_cost: number;
    avg_latency_ms: number;
  }>;
  quality_vs_cost: Array<{
    name: string;
    provider: string;
    cost: number;
    quality: number;
    tokens: number;
    latency: number;
    is_pareto?: boolean;
  }>;
  is_mock: boolean;
}
