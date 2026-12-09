import { type CSSProperties, useEffect, useRef, useState } from "react";
import "./mascota.css";

// "Rombo": la mascota del agente. Un rombo con cara que flota, sigue el puntero con la mirada,
// parpadea y mira a los lados mientras espera, lee (con un escáner) mientras el agente trabaja,
// se alegra con una respuesta, se alarma si hubo una alerta y se duerme si nadie lo usa.
// Clic: da una vuelta. Con "reducir movimiento" activado en el sistema, se queda quieto.
export type EstadoMascota = "neutral" | "pensando" | "contenta" | "alerta";
type Gesto = "" | "parpadeo" | "mira-izq" | "mira-der" | "tararea";

const SUENO_MS = 25_000;

export function Mascota({
  estado = "neutral",
  tamano = 1,
  interactiva = true,
}: {
  estado?: EstadoMascota;
  tamano?: number;
  interactiva?: boolean;
}) {
  const raiz = useRef<HTMLDivElement>(null);
  const [gesto, setGesto] = useState<Gesto>("");
  const [dormida, setDormida] = useState(false);
  const [girando, setGirando] = useState(false);
  const ultimaActividad = useRef(Date.now());
  const dormidaRef = useRef(false);

  const despertar = () => {
    ultimaActividad.current = Date.now();
    if (dormidaRef.current) {
      dormidaRef.current = false;
      setDormida(false);
    }
  };

  // Puntero: mueve la mirada (sin re-renderizar: variables CSS). Cualquier actividad la despierta.
  useEffect(() => {
    if (!interactiva) return;
    const quieto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let cuadro = 0;
    const mover = (e: PointerEvent) => {
      despertar();
      if (quieto || cuadro) return;
      cuadro = requestAnimationFrame(() => {
        cuadro = 0;
        const el = raiz.current;
        if (!el) return;
        const r = el.getBoundingClientRect();
        const x = (e.clientX - (r.left + r.width / 2)) / (window.innerWidth / 2);
        const y = (e.clientY - (r.top + r.height / 2)) / (window.innerHeight / 2);
        el.style.setProperty("--mx", Math.max(-1, Math.min(1, x)).toFixed(3));
        el.style.setProperty("--my", Math.max(-1, Math.min(1, y)).toFixed(3));
      });
    };
    const reloj = window.setInterval(() => {
      if (!dormidaRef.current && Date.now() - ultimaActividad.current > SUENO_MS) {
        dormidaRef.current = true;
        setDormida(true);
      }
    }, 2000);
    window.addEventListener("pointermove", mover, { passive: true });
    window.addEventListener("pointerdown", despertar);
    window.addEventListener("keydown", despertar);
    return () => {
      window.removeEventListener("pointermove", mover);
      window.removeEventListener("pointerdown", despertar);
      window.removeEventListener("keydown", despertar);
      window.clearInterval(reloj);
      cancelAnimationFrame(cuadro);
    };
  }, [interactiva]);

  // Una pregunta o una respuesta también cuentan como actividad.
  useEffect(despertar, [estado]);

  const visual = girando ? "girando" : estado !== "neutral" ? estado : dormida ? "dormida" : "neutral";

  // Gestos al azar mientras espera.
  useEffect(() => {
    setGesto("");
    if (!interactiva || visual !== "neutral") return;
    let siguiente = 0;
    let fin = 0;
    const programar = () => {
      siguiente = window.setTimeout(
        () => {
          const p = Math.random();
          const g: Gesto = p > 0.9 ? "tararea" : p > 0.8 ? "mira-izq" : p > 0.7 ? "mira-der" : p > 0.3 ? "parpadeo" : "";
          setGesto(g);
          fin = window.setTimeout(() => setGesto(""), g === "parpadeo" ? 170 : 1400);
          programar();
        },
        2000 + Math.random() * 3500,
      );
    };
    programar();
    return () => {
      window.clearTimeout(siguiente);
      window.clearTimeout(fin);
    };
  }, [interactiva, visual]);

  const girar = () => {
    if (!interactiva || girando) return;
    setGirando(true);
    window.setTimeout(() => setGirando(false), 950);
  };

  return (
    <div
      ref={raiz}
      className={`mascota m-${visual} ${visual === "neutral" ? gesto : ""}`}
      style={{ "--t": tamano } as CSSProperties}
      onClick={girar}
      aria-hidden="true"
    >
      <div className="mascota-sombra" />
      <div className="mascota-flota">
        <div className="mascota-figura">
          <div className="mascota-cuerpo" />
          <div className="mascota-escaner" />
          <div className="mascota-cara">
            <div className="mascota-ojos">
              <i className="mascota-ojo" />
              <i className="mascota-ojo" />
            </div>
            <div className="mascota-mejillas">
              <i />
              <i />
            </div>
            <i className="mascota-boca" />
          </div>
        </div>
      </div>
      <div className="mascota-aviso">!</div>
      <div className="mascota-zzz">
        <i>z</i>
        <i>z</i>
        <i>z</i>
      </div>
    </div>
  );
}
