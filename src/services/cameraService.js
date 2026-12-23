import { config } from "../config/env.js";
export async function cameraRequest(path, body, timeoutMs = 5000) {
  let response;
  try {
    response = await fetch(config.pythonHub + path, {
      method: body === undefined ? "GET" : "POST",
      signal: AbortSignal.timeout(timeoutMs),
      headers: {
        "Content-Type": "application/json",
        ...(config.deviceToken
          ? { Authorization: `Bearer ${config.deviceToken}` }
          : {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch {
    throw Object.assign(new Error("Không kết nối được Python Hub tại bãi đỗ"), {
      status: 503,
    });
  }
  if (!response.ok)
    throw Object.assign(new Error("Python Hub từ chối yêu cầu"), {
      status: 502,
    });
  return response.json();
}
