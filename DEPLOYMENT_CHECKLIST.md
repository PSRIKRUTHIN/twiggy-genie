# Render rollout and rollback

These are configured targets supplied for the project. The audit used loopback services only.

- [Frontend](https://twiggy-genie-rr61.onrender.com)
- [Backend health](https://twiggy-genie-backend-02aq.onrender.com/health)
- [Remote Streamable HTTP MCP](https://twiggy-genie-backend-02aq.onrender.com/mcp)

## Before rollout

1. Review the [file inventory and checks](V6_AUDIT.md). Set up a separate replica set with the supplied seed data for staging per [README](README.md). Never run seed or evaluation scripts on production.
2. Verify existing backend configuration in Render without copying values to logs. Check `APP_ENV=production`, `FRONTEND_URL` equal to the exact HTTPS UI origin, `MCP_SERVER_URL` equal to the MCP URL above, `MONGODB_URI`, `MONGODB_DB_NAME`, `JWT_SECRET`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `GROQ_API_KEY` and `GROQ_MODEL`. Keep `ADDITIONAL_ALLOWED_ORIGINS` and `ADDITIONAL_ALLOWED_HOSTS` restricted to trusted entries. Check Atlas index permissions for expiring revocations and transaction support. Keep secrets server-side.
3. Review automatic deploy settings before pushing. Record the previous working backend and frontend revisions. Deploy the API first via Render's manual deploy control after review. Use `pip install -r backend/requirements.txt` and `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Verify health, MCP unauthorized rejection and existing bearer clients before releasing the UI.
4. For the static site set `VITE_API_BASE_URL` to the API HTTPS origin without `/api`. Build `npm ci && npm run build` and publish `dist`. Test with a fresh page and clear stale cached assets if needed. Existing memory-only logins require one initial sign-in.

## Browser verification on staging

- Use a test account. Check credentialed CORS preflight for the exact UI origin and custom session headers. Check the login response has `__Host-twiggy`, `Secure`, `HttpOnly`, `SameSite=None`, `Partitioned`, path `/`, no Domain and a bounded Max-Age. Never capture cookie values. Check no bearer was written to browser storage.
- Reload a nonempty cart. The loading screen should precede the restored user and matching cart. Simulate a failed read then retry. Verify expiry, account change in another tab, unauthenticated access and logout followed by reload. Check that foreign Origin logout fails. Verify streamed chat and order tracking.
- Verify the three recommendation prompts from the regression suites against test profiles, spoken amounts, no cart changes, preview invalidation and high-value second approval. Join a group as a different user and verify participant restrictions, host checkout and share totals.
- Test actual browsers including privacy modes. A cross-site cookie may still be blocked. If blocked, route `/api/*` through a trusted same-origin reverse proxy, build with empty `VITE_API_BASE_URL`, keep `FRONTEND_URL` on the UI origin and keep MCP at the API. Preserve Origin, cookies and all Set-Cookie headers, use TLS upstream, disable shared caching, SSE buffering and sensitive logging. Route API requests ahead of any SPA fallback. A redirect changes origin and cannot substitute for proxying. Repeat the tests. No proxy has been provisioned.
- In MCP Inspector choose Streamable HTTP at the MCP URL, supply a disposable authorized test bearer from `/api/auth/login` or `/api/eval/token` in the Authorization header, then list the [13 tools](README.md#registered-mcp-tools) and call `view_cart`. Never pass credentials on a command line, in a URL or in screenshots.
- Watch redacted HTTP status, latency, unexpected 401s, CORS failures and tool errors. On regression roll the frontend back first. Keep revocation enforcement active on the API until issued sessions expire. Avoid reverting to any revision that accepts revoked tokens. Do not restore or reseed production data.

See [MDN cookie attributes](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie) and [OWASP CSRF guidance](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html).
