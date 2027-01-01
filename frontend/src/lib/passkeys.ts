/** Browser WebAuthn helpers. The private key never leaves the device. */

function padBase64(value: string): string {
  const pad = (4 - (value.length % 4)) % 4;
  return value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat(pad);
}

export function bufferToBase64Url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function base64UrlToBuffer(value: string): ArrayBuffer {
  const binary = atob(padBase64(value));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

type JsonOptions = Record<string, unknown>;

function reviveCredentialList(list: unknown): PublicKeyCredentialDescriptor[] | undefined {
  if (!Array.isArray(list)) return undefined;
  return list.map((item) => {
    const row = item as {
      id: string;
      type?: PublicKeyCredentialType;
      transports?: AuthenticatorTransport[];
    };
    return {
      type: row.type || "public-key",
      id: base64UrlToBuffer(String(row.id)),
      transports: row.transports,
    };
  });
}

export function publicKeyFromServer(raw: unknown): PublicKeyCredentialCreationOptions {
  const options = (typeof raw === "string" ? JSON.parse(raw) : raw) as JsonOptions;
  const user = options.user as { id: string; name: string; displayName: string } | undefined;
  return {
    ...(options as unknown as PublicKeyCredentialCreationOptions),
    challenge: base64UrlToBuffer(String(options.challenge || "")),
    user: user
      ? { ...user, id: base64UrlToBuffer(String(user.id)) }
      : (options.user as PublicKeyCredentialUserEntity),
    excludeCredentials: reviveCredentialList(options.excludeCredentials),
  };
}

export function requestKeyFromServer(raw: unknown): PublicKeyCredentialRequestOptions {
  const options = (typeof raw === "string" ? JSON.parse(raw) : raw) as JsonOptions;
  return {
    ...(options as unknown as PublicKeyCredentialRequestOptions),
    challenge: base64UrlToBuffer(String(options.challenge || "")),
    allowCredentials: reviveCredentialList(options.allowCredentials),
  };
}

export function credentialToJson(credential: PublicKeyCredential): Record<string, unknown> {
  const response = credential.response;
  const body: Record<string, unknown> = {
    id: credential.id,
    rawId: bufferToBase64Url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: bufferToBase64Url(response.clientDataJSON),
    },
  };
  const packed = body.response as Record<string, unknown>;
  if ("attestationObject" in response) {
    packed.attestationObject = bufferToBase64Url(
      (response as AuthenticatorAttestationResponse).attestationObject,
    );
  }
  if ("authenticatorData" in response) {
    const assertion = response as AuthenticatorAssertionResponse;
    packed.authenticatorData = bufferToBase64Url(assertion.authenticatorData);
    packed.signature = bufferToBase64Url(assertion.signature);
    if (assertion.userHandle) packed.userHandle = bufferToBase64Url(assertion.userHandle);
  }
  return body;
}

export function passkeysSupported(): boolean {
  return typeof window !== "undefined" && Boolean(window.PublicKeyCredential);
}
