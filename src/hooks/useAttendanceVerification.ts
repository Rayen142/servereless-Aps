import { useCallback, useEffect, useRef, useState } from 'react';
import {
  isPlaceholderPatientName,
  resolveApiEndpoint,
  resolveKnownPatientProfile,
  saveEnrolledProfileCache,
  splitExternalFaceId,
} from '../lib/hospital';

export interface QueueTicket {
  readonly ticketId: string;
  readonly queueNumber: string;
  readonly queueSequence: number;
  readonly currentServingNumber: string;
  readonly currentServingSequence: number;
  readonly latestQueueNumber: string;
  readonly patientsAhead: number;
  readonly estimatedWaitMinutes: number;
  readonly noRm: string;
  readonly fullName: string;
  readonly gender: string;
  readonly poliklinik: string;
  readonly dokter: string;
  readonly room: string;
  readonly status: string;
  readonly issuedAt: string;
  readonly isExistingTicket?: boolean;
}

export interface RecognizedPerson {
  readonly personId: string;
  readonly noRm: string;
  readonly nim: string;
  readonly nik: string;
  readonly fullName: string;
  readonly gender: string;
  readonly age: number;
  readonly poliklinik: string;
  readonly dokter: string;
  readonly similarity: number;
  readonly biometricLatencyMs?: number;
  readonly totalLatencyMs?: number;
  readonly coldStart?: boolean;
  readonly verificationMethod?: string;
  readonly alreadyQueued?: boolean;
  readonly queueTicket?: QueueTicket;
}

export interface VerificationFeedback {
  readonly type: 'success' | 'error';
  readonly message: string;
  readonly person?: RecognizedPerson;
}

export interface EnrollFaceInput {
  readonly fullName: string;
  readonly gender: 'Laki-laki' | 'Perempuan';
  readonly noRm?: string;
  readonly nik?: string;
  readonly age?: number;
  readonly poliklinik?: string;
  readonly image: string;
  readonly extraImages?: readonly string[];
}

export interface EnrollFaceResult {
  readonly success: boolean;
  readonly message: string;
  readonly person?: RecognizedPerson;
}

export interface UseAttendanceVerificationResult {
  readonly isSubmitting: boolean;
  readonly feedback: VerificationFeedback | null;
  readonly liveIdentity: RecognizedPerson | null;
  readonly submit: (image: string, poliklinik?: string) => Promise<void>;
  readonly lookupManual: (query: string, poliklinik?: string) => Promise<boolean>;
  readonly identifyLive: (image: string) => Promise<void>;
  readonly clearLiveIdentity: () => void;
  readonly enrollFace: (input: EnrollFaceInput) => Promise<EnrollFaceResult>;
  readonly reset: () => void;
}

interface VerifyResponse {
  readonly success: boolean;
  readonly message?: string;
  readonly person?: RecognizedPerson;
}

const MESSAGES = {
  notConfigured: 'Endpoint VITE_API_URL belum dikonfigurasi pada .env.local.',
  recorded: 'Identifikasi Berhasil. Jarak Cosine Similarity memenuhi threshold.',
  notRecognized:
    'Identifikasi Gagal. Jarak Cosine Similarity berada di bawah threshold.',
  notFound: 'Nomor Rekam Medis tidak ditemukan pada basis data.',
  unreachable: 'Tidak dapat terhubung ke endpoint backend biometrik.',
  enrollFailed: 'Gagal mendaftarkan vektor biometrik pasien baru.',
} as const;

const parseQueueTicket = (raw: unknown): QueueTicket | undefined => {
  if (typeof raw !== 'object' || raw === null) {
    return undefined;
  }
  const t = raw as Record<string, unknown>;
  if (typeof t.queueNumber !== 'string') {
    return undefined;
  }
  const parts = t.queueNumber.split('-');
  const prefix = parts[0] || 'PL';
  const parsedSeq = Number.parseInt(parts[1] ?? '1', 10);
  const queueSequence =
    typeof t.queueSequence === 'number'
      ? t.queueSequence
      : Number.isFinite(parsedSeq)
        ? parsedSeq
        : 1;
  const fallbackServingSeq = Math.max(1, queueSequence - 3);
  const currentServingSequence =
    typeof t.currentServingSequence === 'number'
      ? t.currentServingSequence
      : fallbackServingSeq;
  const currentServingNumber =
    typeof t.currentServingNumber === 'string'
      ? t.currentServingNumber
      : `${prefix}-${String(currentServingSequence).padStart(3, '0')}`;
  const latestQueueNumber =
    typeof t.latestQueueNumber === 'string'
      ? t.latestQueueNumber
      : t.queueNumber;
  const patientsAhead =
    typeof t.patientsAhead === 'number'
      ? t.patientsAhead
      : Math.max(0, queueSequence - currentServingSequence);
  const estimatedWaitMinutes =
    typeof t.estimatedWaitMinutes === 'number'
      ? t.estimatedWaitMinutes
      : patientsAhead * 8;

  return {
    ticketId: typeof t.ticketId === 'string' ? t.ticketId : '-',
    queueNumber: t.queueNumber,
    queueSequence,
    currentServingNumber,
    currentServingSequence,
    latestQueueNumber,
    patientsAhead,
    estimatedWaitMinutes,
    noRm: typeof t.noRm === 'string' ? t.noRm : '-',
    fullName: typeof t.fullName === 'string' ? t.fullName : '-',
    gender: typeof t.gender === 'string' ? t.gender : '-',
    poliklinik: typeof t.poliklinik === 'string' ? t.poliklinik : 'Poli Umum',
    dokter: typeof t.dokter === 'string' ? t.dokter : '-',
    room: typeof t.room === 'string' ? t.room : 'Lantai 1',
    status: typeof t.status === 'string' ? t.status : 'MENUNGGU',
    issuedAt: typeof t.issuedAt === 'string' ? t.issuedAt : '',
    isExistingTicket: t.isExistingTicket === true,
  };
};

const parseVerifyResponse = (body: unknown): VerifyResponse => {
  if (typeof body !== 'object' || body === null) {
    return { success: false };
  }

  const record = body as Record<string, unknown>;
  const success = record.success === true;
  const message =
    typeof record.message === 'string' ? record.message : undefined;

  const rawPersonIdValue =
    typeof record.personId === 'string' ? record.personId : undefined;
  const parsedExternal = splitExternalFaceId(rawPersonIdValue);
  const rawPersonId = parsedExternal.baseId || rawPersonIdValue;
  const rawFullName =
    typeof record.fullName === 'string' ? record.fullName : undefined;
  const rawNoRmRaw =
    typeof record.noRm === 'string'
      ? record.noRm
      : typeof record.nim === 'string'
        ? record.nim
        : undefined;
  const rawNoRm = rawNoRmRaw
    ? splitExternalFaceId(rawNoRmRaw).baseId || rawNoRmRaw
    : undefined;

  const knownProfile = resolveKnownPatientProfile(rawPersonId, rawNoRm);
  const personId = knownProfile?.personId ?? rawPersonId;
  const noRm =
    rawNoRm && (!rawPersonId || rawNoRm.toUpperCase() !== rawPersonId.toUpperCase())
      ? rawNoRm
      : (knownProfile?.noRm ?? rawNoRm ?? personId ?? '-');
  const fullName = !isPlaceholderPatientName(rawFullName, rawPersonId, rawNoRm, noRm)
    ? rawFullName
    : (knownProfile?.fullName ??
      parsedExternal.embeddedName ??
      splitExternalFaceId(rawFullName).embeddedName ??
      rawFullName ??
      personId);

  const gender =
    typeof record.gender === 'string' && record.gender !== '-'
      ? (knownProfile && isPlaceholderPatientName(rawFullName, rawPersonId, rawNoRm)
          ? knownProfile.gender
          : record.gender)
      : (knownProfile?.gender ?? '-');
  const nik =
    typeof record.nik === 'string' &&
    record.nik !== '-' &&
    record.nik !== '3273010000000001'
      ? record.nik
      : (knownProfile?.nik ?? (typeof record.nik === 'string' ? record.nik : '-'));
  const age =
    knownProfile && isPlaceholderPatientName(rawFullName, rawPersonId, rawNoRm)
      ? knownProfile.age
      : typeof record.age === 'number'
        ? record.age
        : (knownProfile?.age ?? 30);
  const poliklinik =
    typeof record.poliklinik === 'string'
      ? record.poliklinik
      : (knownProfile?.poliklinik ?? 'Poli Umum');
  const dokter =
    typeof record.dokter === 'string'
      ? record.dokter
      : (knownProfile?.dokter ?? '-');
  const rawQueueTicket = parseQueueTicket(record.queueTicket);
  const queueTicket =
    rawQueueTicket && fullName
      ? {
          ...rawQueueTicket,
          fullName: isPlaceholderPatientName(
            rawQueueTicket.fullName,
            rawPersonId,
            rawNoRm,
            noRm,
          )
            ? fullName
            : rawQueueTicket.fullName,
          noRm:
            rawQueueTicket.noRm === rawPersonId && noRm
              ? noRm
              : rawQueueTicket.noRm,
        }
      : rawQueueTicket;
  const alreadyQueued =
    record.alreadyQueued === true || queueTicket?.isExistingTicket === true;
  const similarity =
    typeof record.similarity === 'number'
      ? record.similarity
      : typeof record.confidence === 'number'
        ? record.confidence
        : 0;
  const biometricLatencyMs =
    typeof record.biometricLatencyMs === 'number'
      ? record.biometricLatencyMs
      : undefined;
  const totalLatencyMs =
    typeof record.totalLatencyMs === 'number'
      ? record.totalLatencyMs
      : undefined;
  const coldStart =
    typeof record.coldStart === 'boolean' ? record.coldStart : undefined;
  const verificationMethod =
    typeof record.verificationMethod === 'string'
      ? record.verificationMethod
      : undefined;

  return {
    success,
    message,
    person:
      success && personId && fullName
        ? {
            personId,
            noRm,
            nim: noRm,
            nik,
            fullName,
            gender,
            age,
            poliklinik,
            dokter,
            similarity,
            biometricLatencyMs,
            totalLatencyMs,
            coldStart,
            verificationMethod,
            alreadyQueued,
            queueTicket,
          }
        : undefined,
  };
};

export function useAttendanceVerification(): UseAttendanceVerificationResult {
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<VerificationFeedback | null>(null);
  const [liveIdentity, setLiveIdentity] = useState<RecognizedPerson | null>(
    null,
  );
  const inFlightRef = useRef<AbortController | null>(null);
  const liveInFlightRef = useRef(false);

  const abortInFlight = useCallback(() => {
    inFlightRef.current?.abort();
    inFlightRef.current = null;
  }, []);

  const submit = useCallback(
    async (image: string, poliklinik?: string): Promise<void> => {
      if (inFlightRef.current) {
        return;
      }

      const verifyUrl = resolveApiEndpoint('verify');
      if (!verifyUrl) {
        setFeedback({ type: 'error', message: MESSAGES.notConfigured });
        return;
      }

      const controller = new AbortController();
      inFlightRef.current = controller;
      const isCurrent = (): boolean => inFlightRef.current === controller;

      setIsSubmitting(true);
      setFeedback(null);

      try {
        const response = await fetch(verifyUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ image, poliklinik }),
          signal: controller.signal,
        });
        const body: unknown = await response.json().catch(() => null);
        const payload = parseVerifyResponse(body);

        if (!isCurrent()) {
          return;
        }

        if (payload.person) {
          setLiveIdentity(payload.person);
        }

        setFeedback(
          response.ok && payload.success
            ? {
                type: 'success',
                message: payload.message ?? MESSAGES.recorded,
                person: payload.person,
              }
            : {
                type: 'error',
                message: payload.message ?? MESSAGES.notRecognized,
              },
        );
      } catch {
        if (isCurrent()) {
          setFeedback({ type: 'error', message: MESSAGES.unreachable });
        }
      } finally {
        if (isCurrent()) {
          inFlightRef.current = null;
          setIsSubmitting(false);
        }
      }
    },
    [],
  );

  const lookupManual = useCallback(
    async (query: string, poliklinik?: string): Promise<boolean> => {
      const lookupUrl = resolveApiEndpoint('lookup');
      if (!lookupUrl) {
        setFeedback({ type: 'error', message: MESSAGES.notConfigured });
        return false;
      }

      setIsSubmitting(true);
      setFeedback(null);

      try {
        const response = await fetch(lookupUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            action: 'lookup_manual',
            query: query.trim(),
            noRm: query.trim(),
            poliklinik,
          }),
        });
        const body: unknown = await response.json().catch(() => null);
        const payload = parseVerifyResponse(body);

        if (response.ok && payload.success && payload.person) {
          setLiveIdentity(payload.person);
          setFeedback({
            type: 'success',
            message: payload.message ?? MESSAGES.recorded,
            person: payload.person,
          });
          return true;
        }

        setFeedback({
          type: 'error',
          message: payload.message ?? MESSAGES.notFound,
        });
        return false;
      } catch {
        setFeedback({ type: 'error', message: MESSAGES.unreachable });
        return false;
      } finally {
        setIsSubmitting(false);
      }
    },
    [],
  );

  const identifyLive = useCallback(async (image: string): Promise<void> => {
    if (liveInFlightRef.current) {
      return;
    }

    const verifyUrl = resolveApiEndpoint('verify');
    if (!verifyUrl) {
      return;
    }

    liveInFlightRef.current = true;
    try {
      const response = await fetch(verifyUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image, identifyOnly: true }),
      });
      const body: unknown = await response.json().catch(() => null);
      const payload = parseVerifyResponse(body);
      if (response.ok && payload.success && payload.person) {
        setLiveIdentity((prev) => ({
          ...payload.person!,
          queueTicket: payload.person!.queueTicket ?? prev?.queueTicket,
        }));
      }
    } catch {
      // Abaikan kegagalan identifikasi latar belakang agar stream video tetap mulus
    } finally {
      liveInFlightRef.current = false;
    }
  }, []);

  const clearLiveIdentity = useCallback(() => {
    setLiveIdentity(null);
  }, []);

  const enrollFace = useCallback(
    async (input: EnrollFaceInput): Promise<EnrollFaceResult> => {
      const enrollUrl = resolveApiEndpoint('enroll');
      if (!enrollUrl) {
        return { success: false, message: MESSAGES.notConfigured };
      }

      try {
        const response = await fetch(enrollUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            action: 'enroll',
            fullName: input.fullName,
            gender: input.gender,
            noRm: input.noRm,
            nik: input.nik,
            age: input.age,
            poliklinik: input.poliklinik,
            image: input.image,
            extraImages: input.extraImages,
          }),
        });
        const body: unknown = await response.json().catch(() => null);
        const payload = parseVerifyResponse(body);

        if (response.ok && payload.success) {
          const enrolledPerson = payload.person
            ? {
                ...payload.person,
                fullName: input.fullName.trim() || payload.person.fullName,
              }
            : undefined;
          if (enrolledPerson) {
            saveEnrolledProfileCache({
              personId: enrolledPerson.personId,
              noRm: enrolledPerson.noRm,
              nik: enrolledPerson.nik,
              fullName: enrolledPerson.fullName,
              gender: enrolledPerson.gender,
              age: enrolledPerson.age,
              poliklinik: enrolledPerson.poliklinik,
              dokter: enrolledPerson.dokter,
            });
            setLiveIdentity(enrolledPerson);
          }
          return {
            success: true,
            message:
              payload.message ??
              `Registrasi vektor biometrik ${input.fullName} berhasil.`,
            person: enrolledPerson,
          };
        }

        // Jika server AWS lama menolak karena wajah sudah terdaftar tanpa profil nama
        // (contoh: "Vektor biometrik wajah sudah terdaftar atas nama RM-2026-XXXX (RM-2026-XXXX)"),
        // tautkan nama lengkap yang baru diinput ke kode RM tersebut di cache profil.
        const msgText = payload.message ?? '';
        const dupMatch = msgText.match(
          /sudah terdaftar atas nama\s+([^\s(]+)\s*\(([^)]+)\)/i,
        );
        if (dupMatch) {
          const existingName = dupMatch[1].trim();
          const existingRm = splitExternalFaceId(dupMatch[2].trim()).baseId;
          if (
            existingRm &&
            isPlaceholderPatientName(existingName, existingRm) &&
            input.fullName.trim()
          ) {
            const recoveredProfile = {
              personId: existingRm,
              noRm: existingRm,
              nik: input.nik?.trim() || '3273010000000000',
              fullName: input.fullName.trim(),
              gender: input.gender || 'Laki-laki',
              age: input.age ?? 25,
              poliklinik: input.poliklinik || 'Poli Umum',
              dokter: 'dr. Sinta Maharani',
            };
            saveEnrolledProfileCache(recoveredProfile);
            const recoveredPerson: RecognizedPerson = {
              ...recoveredProfile,
              nim: existingRm,
              similarity: 100,
            };
            setLiveIdentity(recoveredPerson);
            return {
              success: true,
              message: `Profil nama ${recoveredProfile.fullName} berhasil ditautkan ke vektor biometrik ${existingRm}. Silakan gunakan Pindai Wajah.`,
              person: recoveredPerson,
            };
          }
        }

        return {
          success: false,
          message: payload.message ?? MESSAGES.enrollFailed,
        };
      } catch {
        return { success: false, message: MESSAGES.unreachable };
      }
    },
    [],
  );

  const reset = useCallback(() => {
    abortInFlight();
    setIsSubmitting(false);
    setFeedback(null);
  }, [abortInFlight]);

  useEffect(() => abortInFlight, [abortInFlight]);

  return {
    isSubmitting,
    feedback,
    liveIdentity,
    submit,
    lookupManual,
    identifyLive,
    clearLiveIdentity,
    enrollFace,
    reset,
  };
}
