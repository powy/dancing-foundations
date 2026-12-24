import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import {
  authReauthenticate,
  authReauthenticateCode,
  authReauthenticateCodeComplete,
  zAuthReauthenticateCodeCompleteBody,
} from "@/lib/api";
import { emailLanguage } from "@/lib/i18n";

// What a person proves who they are with (ADR-0070, point 1).
type EnteredProof = { kind: "password" | "code"; value: string };

// Refusals are values, a failure is thrown (ADR-0091).
type ProofRefusal = "incorrect" | "too_many";

async function submitPassword(password: string): Promise<"recent" | ProofRefusal> {
  const { response } = await authReauthenticate({ body: { password } });
  switch (response?.status) {
    case 204:
      return "recent";
    case 403:
      return "incorrect";
    case 429:
      return "too_many";
    default:
      throw new Error("unexpected answer");
  }
}

async function submitCode(code: string): Promise<"recent" | ProofRefusal> {
  const body = zAuthReauthenticateCodeCompleteBody.safeParse({ code });
  if (!body.success) {
    return "incorrect";
  }
  const { response, error } = await authReauthenticateCodeComplete({ body: body.data });
  if (response?.status === 204) {
    return "recent";
  }
  if (response?.status === 403 && error?.code === "incorrect_code") {
    return "incorrect";
  }
  if (response?.status === 429) {
    return "too_many";
  }
  throw new Error("unexpected answer");
}

async function requestCode(): Promise<"sent" | "too_many"> {
  const language = emailLanguage();
  const { response } = await authReauthenticateCode({
    body: language === undefined ? {} : { language },
  });
  if (response?.status === 202) {
    return "sent";
  }
  if (response?.status === 429) {
    return "too_many";
  }
  throw new Error("unexpected answer");
}

const withoutSpaces = (code: string) => code.replace(/\s/g, "");

// The proof of identity a form asks for before a sensitive action: `IdentityProofField` shows it,
// and the form runs its action through `proveThen`.
export function useIdentityProof() {
  const [entered, setEntered] = useState<EnteredProof>();
  const [refusal, setRefusal] = useState<ProofRefusal>();
  const [isCodeSent, setIsCodeSent] = useState(false);
  // A code is used once, and the proof it gave lasts: when the action itself is refused (a wrong
  // name), trying again does not submit the code again.
  const [acceptedCode, setAcceptedCode] = useState<string>();

  const codeRequest = useMutation({
    mutationFn: requestCode,
    onMutate: () => setRefusal(undefined),
    onSuccess: (outcome) => {
      if (outcome === "too_many") {
        setRefusal(outcome);
        return;
      }
      setIsCodeSent(true);
      setEntered(undefined);
      setAcceptedCode(undefined);
    },
  });

  async function prove({ kind, value }: EnteredProof): Promise<"recent" | ProofRefusal> {
    if (kind === "password") {
      return submitPassword(value);
    }
    const code = withoutSpaces(value);
    if (code === acceptedCode) {
      return "recent";
    }
    const outcome = await submitCode(code);
    if (outcome === "recent") {
      setAcceptedCode(code);
    }
    return outcome;
  }

  async function proveThen<Outcome extends string>(
    action: () => Promise<Outcome>,
  ): Promise<Exclude<Outcome, "reauthentication_required"> | "unproven"> {
    setRefusal(undefined);
    if (entered === undefined) {
      return "unproven";
    }
    const proven = await prove(entered);
    if (proven !== "recent") {
      setRefusal(proven);
      return "unproven";
    }
    const outcome = await action();
    if (outcome === "reauthentication_required") {
      // The proof of an accepted code became too old: only a new code helps.
      setAcceptedCode(undefined);
      setRefusal("incorrect");
      return "unproven";
    }
    return outcome as Exclude<Outcome, "reauthentication_required">;
  }

  function forget() {
    setEntered(undefined);
    setRefusal(undefined);
    setIsCodeSent(false);
    setAcceptedCode(undefined);
  }

  return {
    entered,
    enter: setEntered,
    isEntered: entered !== undefined && entered.value.trim() !== "",
    refusal,
    isCodeSent,
    codeRequest,
    proveThen,
    forget,
  };
}

export type IdentityProof = ReturnType<typeof useIdentityProof>;
