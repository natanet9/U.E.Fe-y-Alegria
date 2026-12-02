import { useEffect, useRef, useState } from "react";

const API_URL = import.meta.env.VITE_ASSISTANT_API_URL || "http://127.0.0.1:8001";

const INITIAL_MESSAGES = [
  {
    id: "welcome",
    sender: "bot",
    text: "Hola, soy el Asistente Empresarial de Fe y Alegría. ¿En qué puedo orientarte?",
  },
];

export default function App() {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState(INITIAL_MESSAGES);
  const [pending, setPending] = useState(false);
  const [authToken, setAuthToken] = useState("");
  const [usuario, setUsuario] = useState(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [otpToken, setOtpToken] = useState("");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pending]);

  const login = async (event) => {
    event.preventDefault();
    if (authLoading) return;
    setAuthLoading(true);
    setAuthError("");

    try {
      const response = await fetch(`${API_URL}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await response.json();
      if (!response.ok) {
        setAuthError(data.detail || "No se pudo iniciar sesión.");
        return;
      }
      setPassword("");
      if (data.requires_otp) {
        setOtpToken(data.otp_token || "");
        return;
      }
      setAuthToken(data.token);
      setUsuario(data.usuario);
      setMessages(INITIAL_MESSAGES);
    } catch (_error) {
      setAuthError("No se pudo conectar con el servicio de autenticación.");
    } finally {
      setAuthLoading(false);
    }
  };

  const verifyOtp = async (event) => {
    event.preventDefault();
    if (authLoading) return;
    setAuthLoading(true);
    setAuthError("");

    try {
      const response = await fetch(`${API_URL}/api/auth/verify-otp`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ otp_token: otpToken, code: otpCode.trim() }),
      });
      const data = await response.json();
      if (!response.ok) {
        setAuthError(data.detail || "No se pudo verificar el código.");
        return;
      }
      setOtpToken("");
      setOtpCode("");
      setAuthToken(data.token);
      setUsuario(data.usuario);
      setMessages(INITIAL_MESSAGES);
    } catch (_error) {
      setAuthError("No se pudo conectar con el servicio de autenticación.");
    } finally {
      setAuthLoading(false);
    }
  };

  const logout = async (revoke = true) => {
    const token = authToken;
    setAuthToken("");
    setUsuario(null);
    setOtpToken("");
    setOtpCode("");
    setMessages(INITIAL_MESSAGES);
    setAuthError("");
    if (revoke && token) {
      try {
        const response = await fetch(`${API_URL}/api/auth/logout`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) setAuthError("Se cerró esta sesión, pero no se pudo revocar el token del portal.");
      } catch (_error) {
        setAuthError("Se cerró esta sesión, pero no se pudo revocar el token del portal.");
      }
    }
  };

  const send = async (question = input) => {
    const text = question.trim();
    if (!text || pending || !authToken) return;

    setInput("");
    setMessages((current) => [
      ...current,
      { id: `user-${Date.now()}`, sender: "user", text },
    ]);
    setPending(true);

    try {
      const response = await fetch(`${API_URL}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({
          question: text,
        }),
      });
      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({}));
        if (response.status === 401) logout(false);
        throw new Error(errorBody.detail || "El asistente no está disponible.");
      }
      const data = await response.json();
      setMessages((current) => [
        ...current,
        {
          id: `bot-${Date.now()}`,
          sender: "bot",
          text: data.answer,
          source: data.source,
        },
      ]);
    } catch (error) {
      setMessages((current) => [
        ...current,
        {
          id: `error-${Date.now()}`,
          sender: "bot",
          text: error.message || "No se pudo procesar la consulta.",
        },
      ]);
    } finally {
      setPending(false);
    }
  };

  return (
    <>
      <button
        className="assistant-launcher"
        type="button"
        aria-label="Abrir asistente pedagógico"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden="true">✦</span>
      </button>

      {open && (
        <section className="assistant-panel" aria-label="Asistente empresarial">
          <header className="assistant-header">
            <div className="assistant-avatar" aria-hidden="true">🤖</div>
            <div>
              <strong>Asistente Empresarial</strong>
              <small>{usuario?.nombre_completo || "U.E. Fe y Alegría · Personal autorizado"}</small>
            </div>
            {authToken && (
              <button
                className="assistant-logout"
                type="button"
                aria-label="Cerrar sesión"
                onClick={logout}
              >
                Salir
              </button>
            )}
            <button
              type="button"
              aria-label="Cerrar asistente"
              onClick={() => setOpen(false)}
            >
              ×
            </button>
          </header>

          {!authToken ? (
            <div className="assistant-auth">
              <h2>{otpToken ? "Verifica tu identidad" : "Inicia sesión"}</h2>
              <p>Usa tu cuenta del portal para consultar información autorizada.</p>
              {authError && <p className="assistant-auth-error" role="alert">{authError}</p>}
              {otpToken ? (
                <form onSubmit={verifyOtp}>
                  <label htmlFor="assistant-otp">Código de verificación</label>
                  <input
                    id="assistant-otp"
                    autoComplete="one-time-code"
                    inputMode="numeric"
                    value={otpCode}
                    onChange={(event) => setOtpCode(event.target.value)}
                    required
                  />
                  <button type="submit" disabled={!otpCode.trim() || authLoading}>
                    {authLoading ? "Verificando..." : "Verificar"}
                  </button>
                </form>
              ) : (
                <form onSubmit={login}>
                  <label htmlFor="assistant-username">Usuario, correo o CI</label>
                  <input
                    id="assistant-username"
                    autoComplete="username"
                    value={username}
                    onChange={(event) => setUsername(event.target.value)}
                    required
                  />
                  <label htmlFor="assistant-password">Contraseña</label>
                  <input
                    id="assistant-password"
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    required
                  />
                  <button type="submit" disabled={!username.trim() || !password || authLoading}>
                    {authLoading ? "Ingresando..." : "Ingresar"}
                  </button>
                </form>
              )}
            </div>
          ) : (
            <>
              <div className="assistant-messages" aria-live="polite">
                {messages.map((message) => (
                  <article
                    key={message.id}
                    className={`assistant-message ${message.sender}`}
                  >
                    <div>{message.text}</div>
                    {message.source === "groq" && (
                      <small>Respuesta general generada con Groq</small>
                    )}
                  </article>
                ))}
                {pending && (
                  <article className="assistant-message bot">
                    <div className="typing">
                      <i /><i /><i />
                      <span>Consultando información autorizada...</span>
                    </div>
                  </article>
                )}
                <div ref={endRef} />
              </div>

              <form
                className="assistant-composer"
                onSubmit={(event) => {
                  event.preventDefault();
                  send();
                }}
              >
                <input
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  placeholder="Pregunta sobre notas, asistencia o estudio..."
                  maxLength={2000}
                />
                <button type="submit" disabled={!input.trim() || pending}>➔</button>
              </form>
            </>
          )}
        </section>
      )}
    </>
  );
}
