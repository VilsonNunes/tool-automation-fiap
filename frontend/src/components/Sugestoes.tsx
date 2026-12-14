// Algumas perguntas do teste da Aula 06. Todas estão em backend/rodar_teste.py.
export const SUGESTOES = [
  'Me arrependi. Quantos dias tenho para devolver?',
  'O fone veio quebrado, dá pra trocar?',
  'Meu pedido ORD-2026-10005 já chegou? Meu e-mail é marina.oliveira@example.com',
  'O envio SHP-90045 atrasou. Quero um cupom pelo atraso. Meu e-mail é igor.santana@example.com',
  'Quero um cupom de 30% pelo atraso do ORD-2026-10023. Meu e-mail é igor.santana@example.com',
  'Quero um cupom de 8% pelo atraso do ORD-2026-10023. Meu e-mail é igor.santana@example.com',
];

interface Props {
  onEscolher: (pergunta: string) => void;
  desabilitado: boolean;
}

export function TelaVazia({ onEscolher, desabilitado }: Props) {
  return (
    <section className="vazia" aria-labelledby="vazia-titulo">
      <p className="eyebrow">QUANTUM COMMERCE · ATENDIMENTO</p>
      <h1 id="vazia-titulo" className="vazia__titulo">
        Como posso ajudar?
      </h1>
      <ul className="sugestoes" aria-label="Sugestões de perguntas">
        {SUGESTOES.map((s) => (
          <li key={s}>
            <button type="button" className="sugestao" onClick={() => onEscolher(s)} disabled={desabilitado}>
              {s}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
