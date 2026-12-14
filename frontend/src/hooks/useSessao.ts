import { useCallback, useState } from 'react';

const CHAVE = 'quantum.session_id';

function lerOuCriar(): string {
  try {
    const salvo = localStorage.getItem(CHAVE);
    if (salvo) return salvo;
  } catch {
    // localStorage indisponível (aba privada, bloqueio): segue só em memória
  }
  return gravar(crypto.randomUUID());
}

function gravar(id: string): string {
  try {
    localStorage.setItem(CHAVE, id);
  } catch {
    // ignora: o id continua válido nesta aba
  }
  return id;
}

/** session_id persistido em localStorage; novaSessao() gera outro. */
export function useSessao() {
  const [sessionId, setSessionId] = useState(lerOuCriar);
  const novaSessao = useCallback(() => {
    const id = gravar(crypto.randomUUID());
    setSessionId(id);
    return id;
  }, []);
  return { sessionId, novaSessao };
}
