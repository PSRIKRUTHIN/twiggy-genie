import { ArrowRight, CheckCircle2, Lock, Mic, ShieldCheck, Terminal } from 'lucide-react';

export function LandingPage({ onNavigate, isAuthenticated }) {
  return (
    <main className="mx-auto max-w-[1320px] px-4 py-10 sm:px-6 sm:py-16">
      {/* Editorial Hero */}
      <section className="grid grid-cols-1 items-center gap-10 lg:grid-cols-12 lg:gap-12">
        <div className="lg:col-span-5">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-orange-600">
            Remote MCP · LangGraph · Groq API
          </p>
          <h1 className="mt-3 font-display text-[clamp(2.4rem,4.4vw,3.9rem)] font-bold leading-[1.06] tracking-tight text-stone-900 dark:text-stone-100">
            Order safely with an AI agent you can audit.
          </h1>
          <p className="mt-5 max-w-[46ch] text-base leading-relaxed text-stone-600 dark:text-stone-400">
            Twiggy Genie connects conversational English and Hinglish food ordering to a real
            Streamable HTTP MCP server—enforcing allergen, diet, budget, and confirmation rules
            in deterministic backend code before every simulated order.
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <button
              onClick={() => onNavigate(isAuthenticated ? 'chat' : 'register')}
              className="inline-flex items-center gap-2 rounded-xl bg-orange-600 px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-orange-700 cursor-pointer"
            >
              {isAuthenticated ? 'Open Genie Chat' : 'Start Ordering'}
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              onClick={() => onNavigate('restaurants')}
              className="inline-flex items-center gap-2 rounded-xl border border-stone-300 bg-white px-5 py-3 text-sm font-medium text-stone-800 transition-colors hover:bg-stone-100 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
            >
              Browse Menus
            </button>
          </div>

          <p className="mt-6 text-xs text-stone-500 dark:text-stone-400">
            120 restaurants · 3,000 dishes · 6 Indian cities · Simulated order lifecycle
          </p>
        </div>

        <div className="lg:col-span-7">
          <div className="overflow-hidden rounded-3xl border border-stone-200 bg-stone-200 dark:border-stone-800 dark:bg-stone-900">
            <img
              src="/src/assets/images/hero_indian_table_1797862201469.jpg"
              alt="Overhead spread of saffron paneer biryani, crispy masala dosa, garlic naan, cucumber raita, and fresh coriander chutney"
              className="aspect-[16/10] w-full object-cover"
            />
          </div>
        </div>
      </section>

      {/* Core Engineering Pillars */}
      <section className="mt-16 border-t border-stone-200 pt-12 dark:border-stone-800">
        <div className="grid grid-cols-1 gap-8 md:grid-cols-3">
          <div>
            <Terminal className="h-5 w-5 text-orange-600" />
            <h2 className="mt-3 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
              Real Remote MCP Server
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-stone-600 dark:text-stone-400">
              Built with the official Python MCP SDK over Streamable HTTP at{' '}
              <span className="font-mono text-xs text-stone-800 dark:text-stone-200">/mcp</span>.
              Works with Genie, MCP Inspector, Cursor, and Claude Desktop using the same 8 core
              tools and JWT bearer authentication.
            </p>
          </div>

          <div>
            <ShieldCheck className="h-5 w-5 text-green-600" />
            <h2 className="mt-3 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
              Deterministic Safety Guardrails
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-stone-600 dark:text-stone-400">
              Allergen conflicts, strict Jain/veg/eggetarian checks, budget caps, closed-restaurant
              rejections, and untrusted prompt-injection isolation run in Python backend services—
              never relying on LLM prompts alone.
            </p>
          </div>

          <div>
            <Lock className="h-5 w-5 text-orange-600" />
            <h2 className="mt-3 font-display text-lg font-semibold text-stone-900 dark:text-stone-100">
              Atomic Two-Stage Confirmation
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-stone-600 dark:text-stone-400">
              Every checkout issues a cryptographically random, single-use confirmation ID bound
              to your user and cart snapshot. Orders above ₹2,000 enforce a mandatory second
              explicit confirmation step.
            </p>
          </div>
        </div>
      </section>

      {/* Capabilities Band */}
      <section className="mt-14 rounded-3xl border border-stone-200 bg-white p-6 sm:p-10 dark:border-stone-800 dark:bg-[#171513]">
        <div className="grid grid-cols-1 items-center gap-8 md:grid-cols-12">
          <div className="md:col-span-7">
            <h2 className="font-display text-2xl font-bold tracking-tight text-stone-900 dark:text-stone-100">
              Built for real multi-turn ordering, voice, and group carts.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-stone-600 dark:text-stone-400">
              Speak in English or Hinglish via Groq Whisper, inspect every MCP tool call live via
              SSE, split shared group orders with per-member diet warnings, and track persistent
              simulated deliveries through five stages.
            </p>
            <ul className="mt-5 grid grid-cols-1 gap-2 text-sm text-stone-700 sm:grid-cols-2 dark:text-stone-300">
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-green-600" />
                Haversine ETA & live pricing
              </li>
              <li className="flex items-center gap-2">
                <Mic className="h-4 w-4 text-orange-600" />
                Groq Whisper voice ordering
              </li>
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-green-600" />
                MongoDB Atlas async PyMongo
              </li>
              <li className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-green-600" />
                40-intent automated eval harness
              </li>
            </ul>
          </div>
          <div className="flex flex-col gap-3 md:col-span-5 md:items-end">
            <button
              onClick={() => onNavigate('evals')}
              className="w-full rounded-xl border border-stone-300 px-5 py-3 text-sm font-medium text-stone-800 transition-colors hover:bg-stone-100 sm:w-auto dark:border-stone-700 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
            >
              View Evaluation Status
            </button>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Evaluation metrics stay marked Pending until run against a live backend.
            </p>
          </div>
        </div>
      </section>
    </main>
  );
}
