import { forwardRef, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { MENSAGEM_MAX } from '../types';

interface Props {
  enviando: boolean;
  onEnviar: (texto: string) => void;
}

function validar(texto: string): string | null {
  if (!texto.trim()) return 'Digite uma mensagem antes de enviar.';
  if (texto.length > MENSAGEM_MAX)
    return `A mensagem tem ${texto.length} caracteres. O limite é ${MENSAGEM_MAX}.`;
  return null;
}

export const Composer = forwardRef<HTMLTextAreaElement, Props>(function Composer({ enviando, onEnviar }, ref) {
  const [texto, setTexto] = useState('');
  const [erro, setErro] = useState<string | null>(null);
  const interno = useRef<HTMLTextAreaElement | null>(null);

  // Ajusta a altura ao conteúdo (limite definido no CSS por max-height).
  useLayoutEffect(() => {
    const el = interno.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [texto]);

  const enviar = () => {
    if (enviando) return;
    const problema = validar(texto);
    setErro(problema);
    if (problema) return;
    onEnviar(texto.trim());
    setTexto('');
  };

  const aoSubmeter = (e: FormEvent) => {
    e.preventDefault();
    enviar();
  };

  const aoTeclar = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      enviar();
    }
  };

  const excedeu = texto.length > MENSAGEM_MAX;

  return (
    <form className="composer" onSubmit={aoSubmeter} noValidate>
      <label htmlFor="mensagem" className="sr-only">
        Mensagem para o agente
      </label>
      <div className="composer__linha">
        <textarea
          id="mensagem"
          ref={(el) => {
            interno.current = el;
            if (typeof ref === 'function') ref(el);
            else if (ref) ref.current = el;
          }}
          className="composer__campo"
          rows={1}
          value={texto}
          placeholder="Escreva sua pergunta. Enter envia, Shift+Enter quebra a linha."
          onChange={(e) => {
            setTexto(e.target.value);
            if (erro) setErro(null);
          }}
          onKeyDown={aoTeclar}
          aria-invalid={erro ? true : undefined}
          aria-describedby="mensagem-ajuda"
        />
        <button type="submit" className="btn btn--enviar" disabled={enviando}>
          Enviar
        </button>
      </div>
      <div className="composer__meta" id="mensagem-ajuda">
        <span className="composer__erro" role="alert">
          {erro}
        </span>
        <span className={`composer__contador${excedeu ? ' composer__contador--excedeu' : ''}`}>
          {texto.length}/{MENSAGEM_MAX}
        </span>
      </div>
    </form>
  );
});
