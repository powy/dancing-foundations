import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { methodsOptions, useSignInMethods } from "@/components/use-sign-in-methods";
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

// The account got a password since the page read its sign-in methods: a code is refused.
type CodeRefusal = ProofRefusal | "password_required";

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

async function submitCode(code: string): Promise<"recent" | CodeRefusal> {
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
  if (response?.status === 403 && error?.code === "password_required") {
    return "password_required";
  }
  if (response?.status === 429) {
    return "too_many";
  }
  throw new Error("unexpected answer");
}

async function requestCode(): Promise<"sent" | "too_many" | "password_required"> {
  const language = emailLanguage();
  const { response, error } = await authReauthenticateCode({
    body: language === undefined ? {} : { language },
  });
  if (response?.status === 202) {
    return "sent";
  }
  if (response?.status === 403 && error?.code === "password_required") {
    return "password_required";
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
  const queryClient = useQueryClient();
  const methods = useSignInMethods();
  const hasPassword = methods.data?.some((method) => method.kind === "password");
  const kind = hasPassword === undefined ? undefined : hasPassword ? "password" : "code";

  const [typed, setTyped] = useState<EnteredProof>();
  // What was typed counts for the field on the page only: the account can get a password meanwhile.
  const entered = typed?.kind === kind ? typed : undefined;
  const isEmpty =
    entered === undefined ||
    (entered.kind === "code" ? withoutSpaces(entered.value) : entered.value) === "";
  const [refusal, setRefusal] = useState<ProofRefusal>();
  const [isCodeSent, setIsCodeSent] = useState(false);
  // A code is used once, and the proof it gave lasts: when the action itself is refused (a wrong
  // name), trying again does not submit the code again.
  const [acceptedCode, setAcceptedCode] = useState<string>();
  const [isInUse, setIsInUse] = useState(false);

  function forget() {
    setTyped(undefined);
    setRefusal(undefined);
    setIsCodeSent(false);
    setAcceptedCode(undefined);
  }

  function askForPasswordInstead() {
    forget();
    return queryClient.invalidateQueries({ queryKey: methodsOptions.queryKey });
  }

  const codeRequest = useMutation({
    mutationFn: requestCode,
    onMutate: () => setRefusal(undefined),
    onSuccess: async (outcome) => {
      if (outcome === "password_required") {
        await askForPasswordInstead();
        return;
      }
      if (outcome === "too_many") {
        setRefusal(outcome);
        return;
      }
      setIsCodeSent(true);
      setTyped(undefined);
      setAcceptedCode(undefined);
    },
  });

  async function prove(proof: EnteredProof): Promise<"recent" | CodeRefusal> {
    if (proof.kind === "password") {
      return submitPassword(proof.value);
    }
    const code = withoutSpaces(proof.value);
    if (code === acceptedCode) {
      return "recent";
    }
    const outcome = await submitCode(code);
    if (outcome === "recent") {
      setAcceptedCode(code);
    }
    return outcome;
  }

  async function proveAndRun<Outcome extends string>(
    action: () => Promise<Outcome>,
  ): Promise<Exclude<Outcome, "reauthentication_required"> | "unproven"> {
    if (entered === undefined) {
      return "unproven";
    }
    const proven = await prove(entered);
    if (proven === "password_required") {
      await askForPasswordInstead();
      return "unproven";
    }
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

  async function proveThen<Outcome extends string>(action: () => Promise<Outcome>) {
    setRefusal(undefined);
    setIsInUse(true);
    try {
      return await proveAndRun(action);
    } finally {
      setIsInUse(false);
    }
  }

  return {
    // What the account can give, once its sign-in methods are read.
    kind,
    isUnreadable: kind === undefined && methods.isError,
    value: entered?.value ?? "",
    enter: setTyped,
    // A new code replaces the one typed: neither is sent while the other is.
    isReady: !isEmpty && !codeRequest.isPending,
    isInUse,
    refusal,
    isCodeSent,
    codeRequest,
    proveThen,
    forget,
  };
}

export type IdentityProof = ReturnType<typeof useIdentityProof>;
