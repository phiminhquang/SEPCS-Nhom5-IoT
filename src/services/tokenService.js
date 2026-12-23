import jwt from "jsonwebtoken";
import Joi from "joi";
import {
  createCipheriv,
  createDecipheriv,
  createHash,
  randomBytes,
  randomUUID,
} from "node:crypto";
const keySchema = Joi.object({
  accessSecret: Joi.string().min(32).required(),
  refreshSecret: Joi.string()
    .min(32)
    .invalid(Joi.ref("accessSecret"))
    .required(),
  encryptionKey: Joi.string().base64().required(),
  issuer: Joi.string().min(1).required(),
  audience: Joi.string().min(1).required(),
  accessTtl: Joi.number().integer().min(60).max(3600).required(),
  refreshTtl: Joi.number().integer().min(300).max(2592000).required(),
}).unknown(false);
const claimsSchema = Joi.object({
  sub: Joi.string().guid().required(),
  sid: Joi.string().guid().required(),
  jti: Joi.string().guid().required(),
  type: Joi.string().valid("access", "refresh").required(),
  provider: Joi.string().max(14000).required(),
  exp: Joi.number().integer().required(),
  iat: Joi.number().integer().required(),
}).unknown(true);
export function tokenHash(token) {
  return createHash("sha256").update(token).digest("hex");
}
export function createTokenService(
  options,
  clock = () => Math.floor(Date.now() / 1000),
) {
  function configuration() {
    const { error } = keySchema.validate(options);
    if (
      error ||
      Buffer.from(options.encryptionKey || "", "base64").length !== 32
    )
      throw Object.assign(
        new Error(
          "Cần cấu hình JWT_SECRET, JWT_REFRESH_SECRET và AUTH_ENCRYPTION_KEY hợp lệ trong .env",
        ),
        { status: 503 },
      );
    return Buffer.from(options.encryptionKey, "base64");
  }
  function aad(sub, sid, type) {
    return Buffer.from(`${sub}:${sid}:${type}`);
  }
  function encrypt(value, sub, sid, type) {
    const nonce = randomBytes(12),
      cipher = createCipheriv("aes-256-gcm", configuration(), nonce);
    cipher.setAAD(aad(sub, sid, type));
    const encrypted = Buffer.concat([
      cipher.update(value, "utf8"),
      cipher.final(),
    ]);
    return Buffer.concat([nonce, cipher.getAuthTag(), encrypted]).toString(
      "base64url",
    );
  }
  function decrypt(value, sub, sid, type) {
    const bytes = Buffer.from(value, "base64url");
    const decipher = createDecipheriv(
      "aes-256-gcm",
      configuration(),
      bytes.subarray(0, 12),
    );
    decipher.setAAD(aad(sub, sid, type));
    decipher.setAuthTag(bytes.subarray(12, 28));
    return Buffer.concat([
      decipher.update(bytes.subarray(28)),
      decipher.final(),
    ]).toString("utf8");
  }
  function sign(type, sub, sid, provider, expires) {
    configuration();
    return jwt.sign(
      {
        sub,
        sid,
        jti: randomUUID(),
        type,
        provider: encrypt(provider, sub, sid, type),
        iat: clock(),
        exp: expires,
      },
      type === "access" ? options.accessSecret : options.refreshSecret,
      {
        algorithm: "HS256",
        issuer: options.issuer,
        audience:
          type === "access" ? options.audience : options.audience + ":refresh",
      },
    );
  }
  return {
    assertConfigured: configuration,
    issue(
      providerSession,
      user,
      sid = randomUUID(),
      sessionExpires = clock() + options.refreshTtl,
    ) {
      configuration();
      const providerExpires = Number(
        providerSession.expires_at ||
          jwt.decode(providerSession.access_token)?.exp,
      );
      if (
        !user?.id ||
        !providerSession.access_token ||
        !providerSession.refresh_token ||
        !Number.isFinite(providerExpires) ||
        providerExpires <= clock() ||
        sessionExpires <= clock()
      )
        throw Object.assign(
          new Error("Nhà cung cấp chưa trả về phiên hợp lệ"),
          { status: 401 },
        );
      const expiresAt = Math.min(
        clock() + options.accessTtl,
        providerExpires,
        sessionExpires,
      );
      return {
        accessToken: sign(
          "access",
          user.id,
          sid,
          providerSession.access_token,
          expiresAt,
        ),
        refreshToken: sign(
          "refresh",
          user.id,
          sid,
          providerSession.refresh_token,
          sessionExpires,
        ),
        expiresAt,
        sessionExpires,
        sid,
      };
    },
    verify(token, type = "access") {
      configuration();
      try {
        if (typeof token !== "string" || token.length > 16000)
          throw Error("invalid");
        const claims = jwt.verify(
          token,
          type === "access" ? options.accessSecret : options.refreshSecret,
          {
            algorithms: ["HS256"],
            issuer: options.issuer,
            audience:
              type === "access"
                ? options.audience
                : options.audience + ":refresh",
            clockTimestamp: clock(),
            clockTolerance: 0,
          },
        );
        if (
          claimsSchema.validate(claims, { convert: false }).error ||
          claims.type !== type
        )
          throw Error("invalid");
        return {
          ...claims,
          providerToken: decrypt(claims.provider, claims.sub, claims.sid, type),
        };
      } catch {
        throw Object.assign(
          new Error(
            type === "access"
              ? "Access token không hợp lệ hoặc đã hết hạn"
              : "Refresh token không hợp lệ hoặc đã hết hạn",
          ),
          { status: 401 },
        );
      }
    },
  };
}
