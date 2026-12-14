import { useEffect, useState } from 'react';
import { checarSaude } from '../api/chat';

const INTERVALO_MS = 15_000;

/** true = online, false = offline, null = ainda verificando. */
export function useStatusBackend(): boolean | null {
  const [online, setOnline] = useState<boolean | null>(null);

  useEffect(() => {
    let ativo = true;
    const checar = () => {
      checarSaude().then((ok) => {
        if (ativo) setOnline(ok);
      });
    };
    checar();
    const id = setInterval(checar, INTERVALO_MS);
    return () => {
      ativo = false;
      clearInterval(id);
    };
  }, []);

  return online;
}
