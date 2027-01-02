// How the panel writes values and the words that it gives to the names of the records.

export const NONE = "—";
export const UNMEASURED = "não medido";
export const ROLES = ["technical_planner", "tester", "developer", "reviewer", "second_reviewer"];
export const ROLE_NAMES = {
  technical_planner: "Planner", tester: "Tester", developer: "Developer", reviewer: "Reviewer",
  second_reviewer: "Segundo reviewer",
};
// The steps of a diagram: the roles and what the Runner does between them.
export const STEP_NAMES = {
  ...ROLE_NAMES, check: "Conferência", red: "RED", gates: "Gates", integration: "Integração", retomada: "Retomada",
  parada: "Parada",
};
export const DOES = {
  check: "Confere o projeto antes da primeira tarefa do ciclo.",
  technical_planner: "Planeja a entrega e define os critérios.", tester: "Escreve o teste que falha.",
  red: "Confirma que o teste novo falha pela causa informada.", developer: "Implementa e corrige.",
  gates: "Verificações automáticas sobre a entrega.", reviewer: "Aprova ou pede correção.",
  second_reviewer: "Revisa de novo, sem ver o primeiro parecer.",
  integration: "Atualiza com a branch principal, repete os gates e entra.",
  retomada: "Continua o que um ciclo anterior deixou.", parada: "Onde o ciclo parou antes de terminar.",
};
// Sign and words of the state of a box. The sign and the words carry it without the color.
export const STEP_STATES = {
  done: "✓ concluída", now: "● em andamento", returned: "↺ pediu correção", held: "‖ em espera", paused: "◌ pausada",
  cancelled: "✕ cancelada", stopped: "✕ parou aqui", unknown: "? não verificada", next: "○ a seguir",
  skipped: "– não rodou", earlier: "↑ em ciclo anterior", unrecorded: "? sem registro", ahead: "○ não começou",
};
// What the records of a cycle do not have.
export const MISSING = {
  events: "o que aconteceu entre as sessões", end: "como o ciclo terminou", queue: "quais tarefas faltavam",
  times: "a duração de todas as sessões", cost: "o custo de todas as sessões",
};
export const WORKFLOWS = { lightweight: "Leve", standard: "Padrão", critical: "Crítico" };
export const PURPOSES = { implementation: "Entrega", experiment: "Experimento", preparation: "Preparação" };
export const HARNESSES = { "claude-code": "Claude Code", codex: "Codex" };

// Cause of a stop and what to do, as in docs/DOGFOODING.md.
export const CAUSES = {
  quota: ["cota esgotada", "Espere a renovação da cota e retome."],
  provider: ["provedor indisponível", "Espere o horário gravado e retome."],
  model_access: ["modelo indisponível", "Troque o modelo em flexus.yaml, faça o commit e retome."],
  delivery: ["entrega recusada", "Revise a entrega antes de retomar."],
  configuration: ["configuração", "Corrija o ambiente: CLI, modelo, autenticação ou gate."],
  permission: ["sem autorização", "Autorize o uso excedente pago antes de retomar, ou avalie a recusa."],
  security: ["segurança", "Revise os commits antes de continuar."],
  human: ["espera uma pessoa", "Faça a ação indicada no backlog."],
  no_progress: ["sem progresso", "Investigue a falha que se repetiu."],
  interrupted: ["interrompido", "Decida quando continuar."],
  unknown: ["causa não reconhecida", "Leia a mensagem de erro no terminal."],
};
export const cause = name => (CAUSES[name] || [name])[0];
/** Stops without anything wrong in the delivery. */
export const HARMLESS = ["quota", "provider", "interrupted", "model_access"];

export const PASSES = {
  first: "primeira passagem", correction: "correção", recovery: "recuperação", resumed: "continuação",
  restart: "recomeço",
};
export const TOKENS = {
  write: "Escrita de cache", read: "Leitura de cache", output: "Saída", input: "Entrada sem cache",
};
export const SEVERITIES = { high: "alta", medium: "média", low: "baixa" };
export const VERDICTS = { approved: "aprovada", changes_requested: "pediu correção" };
export const RESULTS = {
  accepted: "aceita", changes_requested: "pediu correção", rejected: "recusada pelo Runner", failed: "falhou",
  // Before T127 a refused permission ended the session with this result.
  denied: "parou por permissão recusada", done: "concluída", finished: "concluído", stopped: "parou",
};
const held = ({ result, cause: why }) => result === "failed" && HARMLESS.includes(why);
/** How a session ended, in words and as a mark. Without quota or provider it stopped, and nothing failed. */
export const outcome = row => (held(row) ? `parou: ${cause(row.cause)}`
  : `${RESULTS[row.result] || "sem resultado"}${row.result === "failed" && row.cause ? `: ${cause(row.cause)}` : ""}`);
export const outcomeMark = row => (held(row) ? "‖"
  : { accepted: "✓", changes_requested: "↺", rejected: "✕", failed: "✕" }[row.result] || "?");
export const CATEGORIES = {
  defective_test: "Teste defeituoso", implementation_defect: "Defeito de implementação",
  incorrect_documentation: "Documentação incorreta", missing_coverage: "Cobertura ausente", regression: "Regressão",
  scope: "Escopo", security: "Segurança", unnecessary_code: "Código desnecessário",
  unproven_acceptance: "Aceite não comprovado", design: "Desenho do código",
};
export const ORIGINS = {
  configuration: "Configuração", context: "Contexto", documentation: "Documentação", implementation: "Implementação",
  infrastructure: "Infraestrutura", planning: "Planejamento", testing: "Teste",
};
// What a refused permission would do, who refused it and why the action could not be read.
export const ACTIONS = {
  push: "push", credential: "credencial", cost: "custo", network: "rede", outside: "fora do projeto",
  unknown: "não identificada", delete: "apagar", write: "gravar", git: "Git local", test: "testes", read: "ler",
};
export const REFUSED_BY = { rule: "regra de uma pessoa", hook: "hook de uma pessoa" };
export const UNREADABLE = {
  expansion: "caminho com variável ou expansão", program: "programa ou opção desconhecida",
  complex: "comando complexo", path: "caminho ilegível", tool: "ferramenta desconhecida",
};
export const TOOLS = {
  read: "Leitura de arquivos", search: "Busca", git: "Git", test: "Testes", edit: "Edição", other: "Outros comandos",
};

// Reasons of a cancellation, as the command of the Runner calls them.
export const REASONS = {
  quality: "qualidade da entrega", configuration: "configuração", experiment: "experimento", scope: "escopo",
  infrastructure: "infraestrutura",
};

const compact = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
const cents = { minimumFractionDigits: 2, maximumFractionDigits: 2 };

export function usd(value) {
  if (value == null) return NONE;
  if (value > 0 && value < 0.005) return "< US$ 0,01";
  return `US$ ${value.toLocaleString("pt-BR", cents)}`;
}

/** Price of a million tokens: whole dollars stay short. */
export function rate(value) {
  if (value == null) return NONE;
  const digits = Number.isInteger(value) ? {} : { minimumFractionDigits: 2, maximumFractionDigits: 3 };
  return value.toLocaleString("pt-BR", digits);
}

export const count = value => (value == null ? NONE : compact.format(value));

export function percent(share) {
  if (share == null) return NONE;
  return share > 0 && share < 0.01 ? "< 1%" : `${Math.round(100 * share)}%`;
}

/** Relative change of a price. Beyond the double it reads better as a multiple. */
export function change(value) {
  if (value == null) return "";
  if (Math.abs(value) < 0.005) return "mesmo custo";
  if (value >= 1) {
    return `${(value + 1).toLocaleString("pt-BR", { maximumFractionDigits: value < 9 ? 1 : 0 })}× o custo`;
  }
  return `${value < 0 ? "−" : "+"}${Math.round(100 * Math.abs(value))}%`;
}

/** Below ten minutes the seconds still say something. */
export function duration(seconds) {
  if (seconds == null) return NONE;
  if (seconds > 0 && seconds < 1) return "< 1 s";
  const whole = Math.max(0, Math.round(seconds));
  if (whole < 60) return `${whole} s`;
  if (whole < 600) return `${Math.floor(whole / 60)} min${whole % 60 ? ` ${whole % 60} s` : ""}`;
  const minutes = Math.round(whole / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
}

export const elapsed = moment => (Date.now() - new Date(moment)) / 1000;

const midnight = date => new Date(date.getFullYear(), date.getMonth(), date.getDate());

export function moment(stamp) {
  if (!stamp) return NONE;
  const date = new Date(stamp);
  const hour = date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((midnight(new Date()) - midnight(date)) / 86400000);
  if (days === 0) return `hoje, ${hour}`;
  if (days === 1) return `ontem, ${hour}`;
  return `${date.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })}, ${hour}`;
}

/** A calendar day of the records, "2026-12-22", as "22/12". */
export const day = key => (key ? key.slice(5).split("-").reverse().join("/") : NONE);

export const plural = (value, one, many) => `${value.toLocaleString("pt-BR")} ${value === 1 ? one : many}`;
export const sessionsOf = value => plural(value, "sessão", "sessões");
export const total = values => values.reduce((sum, value) => sum + (value || 0), 0);

/** The effort of a session or role, which may leave it to the harness. */
export const effortName = effort => effort || "esforço do harness";
