"""
K1 — Saf Python Spektral Gürültü Bastırma (Radix-2 FFT & Wiener Maskesi)
ve VAD-Kapılı Otomatik Kazanç Kontrolü (Soft-Knee AGC + Limiter) (`audio/spectral.py`)
İzinli Sahip: Katılımcı 1 (K1)

Özellikler (Harici pip paketi olmadan, yalnızca Python standart kütüphanesi):
- Bit-terslemeli iteratif Cooley-Tukey Radix-2 FFT / IFFT (önceden hesaplanmış tablolar)
- Periyodik Kök-Hann pencereli %50 Overlap-Add (OLA) sürekli çerçeveleyici
  (G[k] = 1.0 pass-through modunda <= 2 LSB Perfect Reconstruction garantisi)
- Yalnızca SILENCE / kalibrasyon sırasında güncellenen frekans alanı noise_psd tahmini
- Decision-Directed (Ephraim-Malah benzeri) a-priori SNR + G_min tabanlı Wiener maskesi
- Yalnızca voice_active == True iken kazanç artıran Soft-Knee AGC + tanh Peak Limiter

GİZLİLİK: Ham ses verisi hiçbir koşulda diske (.wav / .pcm) yazılmaz.
"""

from __future__ import annotations

import math
import sys
from array import array
from typing import Dict, List, Optional, Sequence


class Radix2FFT:
    """
    Özyinelemesiz, bit-terslemeli iteratif Cooley-Tukey Radix-2 FFT / IFFT motoru.
    Bit-tersleme indeksleri ve her aşamanın twiddle katsayıları başlatmada
    bir kez hesaplanır.
    """

    def __init__(self, size: int = 256) -> None:
        if size < 2 or (size & (size - 1)) != 0:
            raise ValueError(f"FFT boyutu 2'nin kuvveti olmalıdır (verilen: {size}).")
        self._n: int = size
        self._bits: int = int(round(math.log2(size)))
        self._inv_n: float = 1.0 / size

        # Bit-tersleme (bit-reversal) permütasyon tablosu
        bits = self._bits
        bit_rev = [0] * size
        for i in range(size):
            rev = 0
            x = i
            for _ in range(bits):
                rev = (rev << 1) | (x & 1)
                x >>= 1
            bit_rev[i] = rev
        self._bit_rev: List[int] = bit_rev

        # Aşama bazlı twiddle tabloları (half = 2, 4, ..., N//2; half = 1 döngüde açılır)
        fwd_stages: List[List[complex]] = []
        inv_stages: List[List[complex]] = []
        half = 2
        while half < size:
            step = half << 1
            angle_step = 2.0 * math.pi / step
            fwd_stages.append(
                [
                    complex(math.cos(-angle_step * k), math.sin(-angle_step * k))
                    for k in range(half)
                ]
            )
            inv_stages.append(
                [
                    complex(math.cos(angle_step * k), math.sin(angle_step * k))
                    for k in range(half)
                ]
            )
            half = step
        self._fwd_stages: List[List[complex]] = fwd_stages
        self._inv_stages: List[List[complex]] = inv_stages

    @property
    def size(self) -> int:
        return self._n

    def _transform(
        self,
        data: Sequence[float | complex],
        stages: List[List[complex]],
    ) -> List[complex]:
        n = self._n
        a = [complex(data[idx]) for idx in self._bit_rev]

        # Aşama 1 (half=1, step=2, twiddle = 1+0j) doğrudan açılır
        for i in range(0, n, 2):
            u = a[i]
            v = a[i + 1]
            a[i] = u + v
            a[i + 1] = u - v

        # Aşama 2..log2(N)
        half = 2
        for twiddles in stages:
            step = half << 1
            for start in range(0, n, step):
                # k = 0 için twiddle = 1+0j
                u0 = a[start]
                v0 = a[start + half]
                a[start] = u0 + v0
                a[start + half] = u0 - v0
                for k in range(1, half):
                    idx1 = start + k
                    idx2 = idx1 + half
                    u = a[idx1]
                    v = a[idx2] * twiddles[k]
                    a[idx1] = u + v
                    a[idx2] = u - v
            half = step

        return a

    def fft(self, samples: Sequence[float | complex]) -> List[complex]:
        """İleri yönlü Radix-2 FFT hesaplar."""
        if len(samples) != self._n:
            raise ValueError(f"Beklenen örnek sayısı {self._n}, verilen {len(samples)}.")
        return self._transform(samples, self._fwd_stages)

    def ifft(self, spectrum: Sequence[complex]) -> List[complex]:
        """Ters yönlü Radix-2 IFFT hesaplar (1/N ölçekli)."""
        if len(spectrum) != self._n:
            raise ValueError(f"Beklenen spektrum boyutu {self._n}, verilen {len(spectrum)}.")
        inv_n = self._inv_n
        raw = self._transform(spectrum, self._inv_stages)
        return [val * inv_n for val in raw]

    def ifft_real(self, spectrum: Sequence[complex]) -> List[float]:
        """Ters yönlü Radix-2 IFFT hesaplar ve gerçek (real) bileşeni döndürür."""
        if len(spectrum) != self._n:
            raise ValueError(f"Beklenen spektrum boyutu {self._n}, verilen {len(spectrum)}.")
        inv_n = self._inv_n
        raw = self._transform(spectrum, self._inv_stages)
        return [val.real * inv_n for val in raw]


class SpectralWienerDenoiser:
    """
    Kök-Hann pencereli %50 Overlap-Add (OLA) + Decision-Directed Wiener
    spektral gürültü bastırma filtresi.

    Ardışık 100 ms (1600 örnek) çerçeveler arasında kalıcı giriş/çıkış OLA
    tamponları koruyarak sıfır kayma, sabit gecikme (192 örnek = 12 ms) ve
    `passthrough=True` (G[k]=1.0) modunda <= 2 LSB Perfect Reconstruction sağlar.
    """

    _EPS: float = 1e-10

    def __init__(
        self,
        fft_size: int = 256,
        hop_size: Optional[int] = None,
        frame_samples: int = 1600,
        noise_ema_beta: float = 0.92,
        dd_alpha: float = 0.90,
        gain_floor: float = 0.12,
        passthrough: bool = False,
    ) -> None:
        self._fft = Radix2FFT(fft_size)
        self._n: int = fft_size
        self._hop: int = (fft_size // 2) if hop_size is None else int(hop_size)
        if self._hop * 2 != self._n:
            raise ValueError("%50 Overlap-Add için hop_size == fft_size // 2 olmalıdır.")

        self._half_bins: int = self._n // 2 + 1
        self._frame_samples: int = max(self._hop, int(frame_samples))
        self._beta: float = min(0.999, max(0.0, float(noise_ema_beta)))
        self._dd_alpha: float = min(0.999, max(0.0, float(dd_alpha)))
        self._g_min: float = min(1.0, max(0.01, float(gain_floor)))
        self._passthrough: bool = bool(passthrough)

        # Analiz ve sentez için periyodik Kök-Hann (sinüs) penceresi:
        # w[n]^2 + w[n + N/2]^2 == 1.0 (tam COLA / Perfect Reconstruction)
        self._window: List[float] = [
            math.sin(math.pi * n / self._n) for n in range(self._n)
        ]

        rem = self._frame_samples % self._hop
        self._initial_pad: int = self._hop + (self._hop - rem if rem != 0 else 0)

        self._in_buf: List[float] = []
        self._out_buf: List[float] = []
        self._ola_tail: List[float] = []
        self._noise_psd: List[float] = []
        self._prev_clean_psd: List[float] = []
        self._noise_initialized: bool = False
        self._noise_update_count: int = 0
        self._total_hops: int = 0
        self._sum_suppression_db: float = 0.0
        self._last_suppression_db: float = 0.0

        self.reset()

    @property
    def fft_size(self) -> int:
        return self._n

    @property
    def hop_size(self) -> int:
        return self._hop

    @property
    def latency_samples(self) -> int:
        """OLA çerçeveleyicinin sabit örnek gecikmesini döndürür (1600 örnek için 192 = 12 ms)."""
        return self._initial_pad

    @property
    def noise_psd(self) -> List[float]:
        """Güncel frekans alanı gürültü güç spektral yoğunluğu vektörünün kopyasını döndürür."""
        return list(self._noise_psd)

    @property
    def avg_suppression_db(self) -> float:
        """İşlenen alt çerçeveler boyunca ortalama Wiener spektral bastırma miktarını (dB) döndürür."""
        if self._total_hops <= 0:
            return 0.0
        return round(self._sum_suppression_db / self._total_hops, 2)

    @property
    def last_suppression_db(self) -> float:
        return round(self._last_suppression_db, 2)

    def reset(self, preserve_noise_psd: bool = False) -> None:
        """OLA tamponlarını ve (isteğe bağlı olarak) gürültü PSD tahminini sıfırlar."""
        self._in_buf = [0.0] * self._initial_pad
        self._out_buf = []
        self._ola_tail = [0.0] * self._hop
        self._prev_clean_psd = [0.0] * self._half_bins
        self._total_hops = 0
        self._sum_suppression_db = 0.0
        self._last_suppression_db = 0.0

        if not preserve_noise_psd or len(self._noise_psd) != self._half_bins:
            self._noise_psd = [self._EPS] * self._half_bins
            self._noise_initialized = False
            self._noise_update_count = 0

    def _process_hop(
        self,
        frame_slice: List[float],
        is_speech: bool,
        force_noise_update: bool,
    ) -> List[float]:
        n = self._n
        hop = self._hop
        half_bins = self._half_bins
        win = self._window

        # 1) Analiz penceresi + ileri FFT
        windowed = [frame_slice[i] * win[i] for i in range(n)]
        spectrum = self._fft.fft(windowed)

        if self._passthrough:
            filtered_spec = spectrum
            self._last_suppression_db = 0.0
        else:
            eps = self._EPS
            noise_psd = self._noise_psd
            prev_clean_psd = self._prev_clean_psd

            power = [0.0] * half_bins
            for k in range(half_bins):
                c = spectrum[k]
                power[k] = c.real * c.real + c.imag * c.imag

            # 2) Gürültü PSD güncellemesi: Yalnızca SILENCE veya kalibrasyonda güncellenir
            should_update_noise = force_noise_update
            if not should_update_noise and not is_speech:
                if not self._noise_initialized:
                    should_update_noise = True
                else:
                    # Çerçeve içi ani konuşma başlangıcının noise_psd'yi kirletmesini engelle
                    sig_energy = sum(power[1:])
                    noise_energy = sum(noise_psd[1:])
                    if sig_energy <= max(noise_energy * 3.0, eps * half_bins):
                        should_update_noise = True

            if should_update_noise:
                if not self._noise_initialized:
                    for k in range(half_bins):
                        noise_psd[k] = max(power[k], eps)
                    self._noise_initialized = True
                    self._noise_update_count = 1
                else:
                    beta = 0.70 if (force_noise_update or self._noise_update_count < 6) else self._beta
                    one_minus_beta = 1.0 - beta
                    for k in range(half_bins):
                        noise_psd[k] = max(
                            beta * noise_psd[k] + one_minus_beta * power[k],
                            eps,
                        )
                    self._noise_update_count += 1

            # 3) Decision-Directed a-priori SNR & G_min tabanlı Wiener maskesi
            alpha = self._dd_alpha
            one_minus_alpha = 1.0 - alpha
            g_min = self._g_min

            gains = [1.0] * half_bins
            gain_sum = 0.0
            for k in range(half_bins):
                n_psd = noise_psd[k]
                if n_psd < eps:
                    n_psd = eps
                gamma = power[k] / n_psd
                gamma_excess = gamma - 1.0 if gamma > 1.0 else 0.0
                xi = alpha * (prev_clean_psd[k] / n_psd) + one_minus_alpha * gamma_excess
                g = xi / (1.0 + xi)
                if g < g_min:
                    g = g_min
                gains[k] = g
                prev_clean_psd[k] = (g * g) * power[k]
                gain_sum += g

            mean_gain = gain_sum / half_bins
            supp_db = max(0.0, -20.0 * math.log10(max(mean_gain, 1e-4)))
            self._last_suppression_db = supp_db
            self._sum_suppression_db += supp_db
            self._total_hops += 1

            # 4) Orijinal fazı koruyarak simetrik kazanç maskesi uygulama
            filtered_spec = [0j] * n
            filtered_spec[0] = spectrum[0] * gains[0]
            filtered_spec[hop] = spectrum[hop] * gains[hop]
            for k in range(1, hop):
                gk = gains[k]
                filtered_spec[k] = spectrum[k] * gk
                filtered_spec[n - k] = spectrum[n - k] * gk

        # 5) Ters IFFT + sentez penceresi + %50 Overlap-Add
        time_dom = self._fft.ifft_real(filtered_spec)
        ola_tail = self._ola_tail
        out_hop = [ola_tail[i] + time_dom[i] * win[i] for i in range(hop)]
        self._ola_tail = [time_dom[hop + i] * win[hop + i] for i in range(hop)]
        return out_hop

    def process_samples(
        self,
        samples: Sequence[float],
        is_speech: bool = False,
        force_noise_update: bool = False,
    ) -> List[float]:
        """Normalize `[-1.0, 1.0]` örnek listesini OLA + Wiener filtresinden geçirir."""
        count = len(samples)
        if count <= 0:
            return []

        self._in_buf.extend(samples)
        n = self._n
        hop = self._hop

        while len(self._in_buf) >= n:
            subframe = self._in_buf[:n]
            del self._in_buf[:hop]
            out_hop = self._process_hop(
                subframe,
                is_speech=is_speech,
                force_noise_update=force_noise_update,
            )
            self._out_buf.extend(out_hop)

        if len(self._out_buf) >= count:
            result = self._out_buf[:count]
            del self._out_buf[:count]
            return result

        # Farklı çerçeve boyutları için güvenli sıfır tamamlama
        deficit = count - len(self._out_buf)
        result = self._out_buf[:] + [0.0] * deficit
        self._out_buf.clear()
        return result

    def process(
        self,
        pcm_bytes: bytes,
        is_speech: bool = False,
        force_noise_update: bool = False,
    ) -> bytes:
        """16-bit little-endian mono PCM baytlarını frekans alanında bastırıp PCM döndürür."""
        sample_count = len(pcm_bytes) // 2
        if sample_count <= 0:
            return b""

        samples_i16 = array("h")
        samples_i16.frombytes(pcm_bytes[: sample_count * 2])
        if sys.byteorder != "little":
            samples_i16.byteswap()

        inv_scale = 1.0 / 32768.0
        norm_in = [s * inv_scale for s in samples_i16]
        norm_out = self.process_samples(
            norm_in,
            is_speech=is_speech,
            force_noise_update=force_noise_update,
        )

        out_i16 = array("h", [0] * sample_count)
        for i in range(sample_count):
            scaled = norm_out[i] * 32768.0
            val = int(scaled + 0.5) if scaled >= 0.0 else int(scaled - 0.5)
            if val > 32767:
                val = 32767
            elif val < -32768:
                val = -32768
            out_i16[i] = val

        if sys.byteorder != "little":
            out_i16.byteswap()
        return out_i16.tobytes()


class VadGatedAGC:
    """
    VAD Kapılı Yumuşak Eşikli Otomatik Kazanç Kontrolü (Soft-Knee AGC)
    ve `tanh` tabanlı Tepe Sınırlayıcı (Peak Limiter).

    - Yalnızca `voice_active == True` (`SPEECH` / `HANGOVER`) iken kazancı artırır.
    - `SILENCE` durumundayken kazanç asla yükseltilmez (Noise Pumping koruması).
    - `tanh` soft-knee peak limiter örnekleri `[-32768, 32767]` içinde tutarak
      yeni kırpılma (`clipping`) oluşmasını önler.
    """

    def __init__(
        self,
        target_rms: float = 0.12,
        min_gain: float = 0.5,
        max_gain: float = 4.0,
        attack_coeff: float = 0.35,
        release_coeff: float = 0.15,
        silence_decay: float = 0.10,
        knee_width: float = 0.03,
        limiter_threshold: float = 0.85,
        limiter_ceiling: float = 0.96,
    ) -> None:
        self._target_rms: float = max(1e-3, float(target_rms))
        self._min_gain: float = max(0.05, float(min_gain))
        self._max_gain: float = max(self._min_gain, float(max_gain))
        self._attack: float = min(1.0, max(0.01, float(attack_coeff)))
        self._release: float = min(1.0, max(0.01, float(release_coeff)))
        self._silence_decay: float = min(1.0, max(0.01, float(silence_decay)))
        self._knee_width: float = max(1e-4, float(knee_width))
        self._limiter_ceiling: float = min(0.975, max(0.6, float(limiter_ceiling)))
        self._limiter_threshold: float = min(
            self._limiter_ceiling - 0.02, max(0.5, float(limiter_threshold))
        )

        self._current_gain: float = 1.0
        self._last_applied_gain: float = 1.0

    @property
    def current_gain(self) -> float:
        return round(self._current_gain, 4)

    def reset(self) -> None:
        """Kazanç durumunu birim kazanca (1.0) sıfırlar."""
        self._current_gain = 1.0
        self._last_applied_gain = 1.0

    def process(
        self,
        pcm_bytes: bytes,
        rms_level: float,
        voice_active: bool,
    ) -> bytes:
        """
        Çerçeveye VAD-kapılı yumuşak kazanç rampası ve `tanh` tepe sınırlayıcı uygular.
        """
        sample_count = len(pcm_bytes) // 2
        if sample_count <= 0:
            return b""

        prev_gain = self._current_gain
        start_applied = self._last_applied_gain

        if voice_active:
            eff_rms = max(float(rms_level), 1e-4)
            raw_ratio = self._target_rms / eff_rms
            diff = abs(self._target_rms - eff_rms)
            if diff < self._knee_width:
                # Hedef civarında yumuşak diz (soft-knee) geçişi
                blend = (diff / self._knee_width) ** 2
                desired_gain = 1.0 + blend * (raw_ratio - 1.0)
            else:
                desired_gain = raw_ratio

            if desired_gain < self._min_gain:
                desired_gain = self._min_gain
            elif desired_gain > self._max_gain:
                desired_gain = self._max_gain

            coeff = self._attack if desired_gain < prev_gain else self._release
            new_gain = prev_gain + coeff * (desired_gain - prev_gain)
            end_applied = new_gain
        else:
            # Noise Pumping Koruması: SILENCE durumunda kazanç ASLA yükseltilmez
            if prev_gain > 1.0:
                new_gain = max(1.0, prev_gain - self._silence_decay * (prev_gain - 1.0))
            else:
                new_gain = prev_gain
            # Sessizlik çerçevelerinde arka plan gürültüsü asla 1.0x üzerine çıkarılmaz
            end_applied = min(new_gain, 1.0)

        self._current_gain = new_gain
        self._last_applied_gain = end_applied

        # Birim kazanç ve sınırlama gerekmeyen hızlı yol
        samples_i16 = array("h")
        samples_i16.frombytes(pcm_bytes[: sample_count * 2])
        if sys.byteorder != "little":
            samples_i16.byteswap()

        inv_scale = 1.0 / 32768.0
        tau = self._limiter_threshold
        headroom = self._limiter_ceiling - tau
        inv_headroom = 1.0 / headroom
        step_g = (end_applied - start_applied) / sample_count

        out_i16 = array("h", [0] * sample_count)
        g = start_applied
        for i in range(sample_count):
            u = (samples_i16[i] * inv_scale) * g
            g += step_g

            # Yumuşak tanh tepe sınırlayıcı (yeni clipping üretimini engeller)
            if u > tau:
                u = tau + headroom * math.tanh((u - tau) * inv_headroom)
            elif u < -tau:
                u = -(tau + headroom * math.tanh((-u - tau) * inv_headroom))

            scaled = u * 32768.0
            val = int(scaled + 0.5) if scaled >= 0.0 else int(scaled - 0.5)
            if val > 32767:
                val = 32767
            elif val < -32768:
                val = -32768
            out_i16[i] = val

        if sys.byteorder != "little":
            out_i16.byteswap()
        return out_i16.tobytes()

    def get_config_summary(self) -> Dict[str, float]:
        return {
            "target_rms": self._target_rms,
            "min_gain": self._min_gain,
            "max_gain": self._max_gain,
            "limiter_threshold": self._limiter_threshold,
            "current_gain": self.current_gain,
        }
