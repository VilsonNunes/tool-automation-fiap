// Contrato da API entre o front e o backend. Não altere os nomes dos campos.

export type Intent = 'pedido' | 'politica' | 'cupom' | 'ambos' | 'recusa' | 'outros' | 'desconhecida';

export interface ChatRequest {
  session_id: string;
  message: string; // 1 a 2000 caracteres
}

export interface Fonte {
  doc: string; // ex.: "quantum_returns.md"
  secao: string; // ex.: "3.1"
  score: number; // 0 a 1
}

// Uma chamada à API da Quantum Commerce feita por uma ferramenta
export interface Endpoint {
  metodo: string; // GET ou POST
  rota: string; // a partir de /api/v1, ex.: "/orders/ORD-2026-10005"
  status: number | string; // status HTTP, "cache" ou "sem resposta"
}

// Uma regra de negócio avaliada dentro de uma ferramenta (tools.checar no backend)
export interface Regra {
  nome: string; // ex.: "dono do pedido"
  ok: boolean; // false = a regra recusou
  detalhe: string; // motivo da recusa
}

// Uma ferramenta que o agente executou para montar a resposta
export interface Chamada {
  nome: string; // ex.: "consultar_pedido"
  argumentos: Record<string, unknown>;
  ok: boolean; // false quando a ferramenta devolveu erro ou a regra recusou
  endpoints: Endpoint[];
  regras: Regra[];
  erro: string; // mensagem de erro que voltou para o LLM
  ms: number;
}

// Um passo do processamento da mensagem, na ordem em que aconteceu
export type TipoEtapa = 'verificacao' | 'llm' | 'ferramenta' | 'validacao' | 'resposta' | 'erro';

export interface Etapa {
  tipo: TipoEtapa;
  titulo: string;
  detalhe: string;
  status: 'ok' | 'aviso' | 'erro';
  passo: number | null; // rodada do loop do agente
  ms: number | null;
  ferramenta: Chamada | null;
}

export interface ChatResponse {
  answer: string;
  sources: Fonte[];
  needs_human: boolean;
  intent: Intent;
  ferramentas: Chamada[];
  etapas: Etapa[];
}

export interface HealthResponse {
  status: string;
}

export const MENSAGEM_MIN = 1;
export const MENSAGEM_MAX = 2000;
