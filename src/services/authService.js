import { config } from "../config/env.js";
import { userModel } from "../models/userModel.js";
import { jwtSessionModel } from "../models/jwtSessionModel.js";
import { createTokenService, tokenHash } from "./tokenService.js";
export function createAuthService({
  tokens,
  users = userModel,
  sessions = jwtSessionModel,
  clock = () => Date.now(),
}) {
  const pending = new Map(),
    recent = new Map();
  function response(issued, user) {
    return {
      access_token: issued.accessToken,
      token_type: "Bearer",
      expires_at: issued.expiresAt,
      expires_in: Math.max(0, issued.expiresAt - Math.floor(clock() / 1000)),
      user: { id: user.id, email: user.email },
    };
  }
  function invalid() {
    throw Object.assign(
      new Error("Phiên đăng nhập đã hết hạn hoặc bị thu hồi"),
      { status: 401 },
    );
  }
  return {
    ensureConfigured: () => tokens.assertConfigured(),
    async issue(data) {
      const issued = tokens.issue(data.session, data.user);
      await sessions.create(
        data.session.access_token,
        issued.sid,
        tokenHash(issued.refreshToken),
        new Date(issued.sessionExpires * 1000).toISOString(),
      );
      return {
        body: response(issued, data.user),
        refreshToken: issued.refreshToken,
        sessionExpires: issued.sessionExpires,
      };
    },
    async authenticate(accessToken) {
      const claims = tokens.verify(accessToken, "access");
      const row = await sessions.find(claims.providerToken, claims.sid);
      if (
        !row ||
        row.user_id !== claims.sub ||
        row.revoked_at ||
        Date.parse(row.expires_at) <= clock()
      )
        invalid();
      return {
        data: {
          user: { id: claims.sub },
          providerToken: claims.providerToken,
          sessionId: claims.sid,
        },
        error: null,
      };
    },
    async refresh(refreshToken) {
      const claims = tokens.verify(refreshToken, "refresh"),
        hash = tokenHash(refreshToken);
      const cached = recent.get(hash);
      if (cached && cached.until > clock()) return cached.result;
      const previous = pending.get(claims.sid) || Promise.resolve();
      let release;
      const next = new Promise((resolve) => {
        release = resolve;
      });
      pending.set(claims.sid, next);
      await previous;
      try {
        const cached = recent.get(hash);
        if (cached && cached.until > clock()) return cached.result;
        const { data, error } = await users.refresh(claims.providerToken);
        if (error || !data?.session || data.user?.id !== claims.sub) invalid();
        const issued = tokens.issue(
          data.session,
          data.user,
          claims.sid,
          claims.exp,
        );
        const rotated = await sessions.rotate(
          data.session.access_token,
          claims.sid,
          hash,
          tokenHash(issued.refreshToken),
        );
        if (!rotated) invalid();
        const result = {
          body: response(issued, data.user),
          refreshToken: issued.refreshToken,
          sessionExpires: issued.sessionExpires,
        };
        recent.set(hash, { result, until: clock() + 2000, sid: claims.sid });
        const timer = setTimeout(() => recent.delete(hash), 2000);
        timer.unref?.();
        return result;
      } finally {
        release();
        if (pending.get(claims.sid) === next) pending.delete(claims.sid);
      }
    },
    async revokeSession(providerToken, sessionId, userId) {
      const row = await sessions.find(providerToken, sessionId);
      if (!row || row.user_id !== userId) return false;
      await sessions.revoke(providerToken, sessionId);
      for (const [hash, item] of recent)
        if (item.sid === sessionId) recent.delete(hash);
      return true;
    },
    async logout(providerToken, sessionId, refreshToken, userId) {
      await sessions.revoke(providerToken, sessionId);
      for (const [hash, item] of recent)
        if (item.sid === sessionId) recent.delete(hash);
      if (refreshToken) {
        try {
          const claims = tokens.verify(refreshToken, "refresh");
          if (claims.sid === sessionId && claims.sub === userId)
            await users.logout(
              {
                access_token: providerToken,
                refresh_token: claims.providerToken,
              },
              userId,
            );
        } catch {}
      }
    },
    accessProviderToken(accessToken, sessionId, userId) {
      const claims = tokens.verify(accessToken, "access");
      if (claims.sid !== sessionId || claims.sub !== userId) invalid();
      return claims.providerToken;
    },
    refreshProviderToken(refreshToken, sessionId, userId) {
      const claims = tokens.verify(refreshToken, "refresh");
      if (claims.sid !== sessionId || claims.sub !== userId) invalid();
      return claims.providerToken;
    },
  };
}
export const tokenService = createTokenService({
  accessSecret: config.jwtSecret,
  refreshSecret: config.jwtRefreshSecret,
  encryptionKey: config.authEncryptionKey,
  issuer: config.jwtIssuer,
  audience: "sepcs-api",
  accessTtl: config.jwtAccessTtl,
  refreshTtl: config.jwtRefreshTtl,
});
export const authService = createAuthService({ tokens: tokenService });
