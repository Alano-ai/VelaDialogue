"""Qwen3-TTS CustomVoice streaming voice. Single CUDA worker, short utterances only."""
import os
import sys
from types import SimpleNamespace

from local_env import tools
import numpy as np
import torch


class CodeGraph:
    """Capture the fixed 15-step, batch-one residual-code prediction on CUDA.

    The talker, codec and model weights are unchanged. Sampling uses the
    checkpoint's top-k/temperature defaults. A different RNG sequence is expected.
    """
    def __init__(self, predictor, example):
        self.net = predictor
        self.x = example.clone()
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(3):
                self._predict()
        torch.cuda.current_stream().wait_stream(stream)
        self.graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(self.graph, stream=stream):
            self.ids = self._predict()

    def _predict(self):
        ids = []
        cache = None
        for step in range(15):
            result = self.net(inputs_embeds=self.x if not step else None,
                              input_ids=ids[-1] if step else None, generation_steps=step,
                              past_key_values=cache, use_cache=True, return_dict=True)
            cache = result.past_key_values
            values, indices = (result.logits[:, -1, :].float()/0.9).topk(50)
            probs = values.softmax(-1)
            # Exponential race samples one category without host synchronization.
            chosen = (probs/torch.empty_like(probs).exponential_()).argmax(-1, keepdim=True)
            ids.append(indices.gather(1,chosen))
        return torch.cat(ids, dim=-1)

    def __call__(self, x):
        self.x.copy_(x)
        self.graph.replay()
        return SimpleNamespace(sequences=self.ids.clone())


def install_graph(net):
    original = net.generate
    graph = None

    def predict(*args, **kw):
        nonlocal graph
        x = kw.get('inputs_embeds')
        if (args or x is None or x.shape[:2] != (1,2) or kw.get('max_new_tokens') != 15
                or not kw.get('do_sample') or kw.get('top_k') != 50 or kw.get('top_p') != 1
                or kw.get('temperature') != .9):
            return original(*args, **kw)
        if graph is None:
            graph = CodeGraph(net, x)
            print('Residual predictor CUDA graph ready')
        return graph(x)
    net.generate = predict


def install_talker_graph(model):
    """Single unpadded prompt only. Keep a private fixed-size KV buffer for decode.

    Let Transformers handle prompt prefill, sampling and position advancement.
    The caller consumes only the final layer of each one-token step.
    """
    from transformers.cache_utils import StaticCache
    from transformers.modeling_outputs import BaseModelOutputWithPast
    capacity = 256
    kv = StaticCache(config=model.config, max_cache_len=capacity)
    original = model.forward
    graph = None
    positions = torch.arange(capacity, device='cuda')

    def step():
        allowed = (positions <= offset).view(1, 1, 1, -1)
        return original(inputs_embeds=x, past_key_values=kv, position_ids=pos,
                        cache_position=offset, attention_mask=allowed,
                        use_cache=True, output_hidden_states=False).last_hidden_state

    def forward(*args, **kw):
        nonlocal graph, x, pos, offset, hidden
        embeds = kw['inputs_embeds']
        if embeds.shape[0] != 1:
            raise ValueError('Only single utterances are supported')
        if embeds.shape[1] > 1:
            if embeds.shape[1] + 160 > capacity or not kw['attention_mask'].all():
                raise ValueError('Use a shorter unpadded utterance')
            result = original(*args, **kw)
            # The public cache tracks the prompt. Only this private cache is used
            # for token steps. The mask excludes prior utterances beyond offset.
            for i, layer in enumerate(result.past_key_values.layers):
                kv.update(layer.keys, layer.values, i, {'cache_position': kw['cache_position']})
            return result
        if graph is None:
            x = embeds.clone()
            pos = kw['position_ids'].contiguous().clone()
            offset = kw['cache_position'].clone()
            stream = torch.cuda.Stream()
            stream.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(stream):
                for _ in range(3):
                    reference = step()
            torch.cuda.current_stream().wait_stream(stream)
            graph = torch.cuda.CUDAGraph()
            with torch.cuda.graph(graph, stream=stream):
                hidden = step()
            graph.replay()
            torch.testing.assert_close(hidden, reference, rtol=.01, atol=.01)
            print('Talker CUDA graph ready')
        else:
            x.copy_(embeds)
            pos.copy_(kw['position_ids'])
            offset.copy_(kw['cache_position'])
            graph.replay()
        y = hidden.clone()
        return BaseModelOutputWithPast(last_hidden_state=y, hidden_states=(y,),
                                       past_key_values=kw['past_key_values'])

    x = pos = offset = hidden = None
    model.forward = forward


def leading_padding(wave):
    """Detect a 10 ms active frame, leave 50 ms for soft onsets."""
    frames = wave[:len(wave)//240*240].reshape(-1,240)
    active = np.flatnonzero(np.mean(frames**2,axis=1) > 10**(-48/10))
    return max(0, int(active[0])*240-1200) if len(active) else len(wave)


class QwenVoice:
    def __init__(self, size='1.7B', folder=None, speaker='Serena'):
        self.speaker = speaker
        sys.path.insert(0, str(tools/'qwen-voice'))
        os.environ.update(HF_HOME=str(tools/'qwen-cache'), TRANSFORMERS_OFFLINE='1')
        from qwen_tts import Qwen3TTSModel
        if size not in ('1.7B','0.6B'):
            raise ValueError(size)
        if folder is None:
            from settings import library
            folder = library() / f'Qwen/Qwen3-TTS-12Hz-{size}-CustomVoice'
        self.tts = Qwen3TTSModel.from_pretrained(
            str(folder), device_map='cuda:0',
            dtype=torch.bfloat16, attn_implementation='sdpa', local_files_only=True)
        self.talker = self.tts.model.talker
        install_graph(self.talker.code_predictor)
        install_talker_graph(self.talker.model)

    @torch.inference_mode()
    def say(self, text, emit, *, cancelled, tail, instruct=None):
        """Emit causal PCM prefixes and flush the remaining tail from the full decode."""
        codes = []
        cursor = 0
        trim = 0
        def receive(module, args, out):
            nonlocal cursor, trim
            if cancelled():
                raise InterruptedError('语音生成已取消')
            ids = out.hidden_states[-1]
            if ids is None:
                return
            codes.append(ids[0])
            # Keep one lookahead frame and amortize subsequent decoder invocations.
            if len(codes) < 4 or len(codes) % (6 if cursor else 2):
                return
            waves, rate = self.tts.model.speech_tokenizer.decode([{'audio_codes':torch.stack(codes)}])
            stop = len(waves[0])-1920
            if not cursor:
                trim = leading_padding(waves[0][:stop])
                # Reserve enough voiced audio for the next chunk.
                if stop-trim < 4800:
                    return
            if stop > cursor and rate == 24000:
                emit(waves[0][cursor or trim:stop].copy())
                cursor = stop

        hook = self.talker.register_forward_hook(receive)
        try:
            waves, rate = self.tts.generate_custom_voice(text=text, speaker=self.speaker,
                language='Chinese', max_new_tokens=160, instruct=instruct)
        finally:
            hook.remove()
        if rate != 24000 or cursor > len(waves[0]) or len(waves[0]) >= 159*1920:
            raise RuntimeError('Unexpected sample rate, invalid prefix or length limit')
        if not cursor:
            trim = leading_padding(waves[0])
        last = np.asarray(waves[0][cursor or trim:], dtype=np.float32)
        if not len(last) or not np.isfinite(last).all():
            raise ValueError('无效的语音尾段')
        tail(last)
