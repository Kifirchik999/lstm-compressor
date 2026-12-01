"""Параллельные LSTM/GRU и обучаемая поправка к логитам из истории."""
import random
import numpy as np
import torch
from torch import nn

FREQ_SCALE = 16_000_000
ORDERS = (8, 6, 4, 3, 2, 1)


def configure_cpu(seed):
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


class ByteModel(nn.Module):
    def __init__(self, vocab, embedding, hidden, memory=True):
        super().__init__()
        self.vocab = vocab
        self.embedding = nn.Embedding(vocab, embedding)
        self.rnn = nn.LSTM(embedding, hidden, batch_first=True)
        self.gru = nn.GRU(embedding, hidden // 4, batch_first=True)
        self.output = nn.Linear(hidden + hidden // 4, vocab)
        self.strength = nn.Parameter(torch.ones(14))
        self.memory = memory
        self.cache = {}
        self.seen = 1
        self.contexts = []
        self.base_logits = None

    def forward(self, x, state):
        embedding = self.embedding(x)
        values, lstm_state = self.rnn(embedding, state[:2])
        short_values, gru_state = self.gru(embedding, state[2])
        state = (lstm_state[0], lstm_state[1], gru_state)
        features = torch.cat((values[:, -1], short_values[:, -1]), dim=1)
        logits = self.output(features)
        self.base_logits = logits
        self.contexts = x.tolist()
        if self.memory:
            prior = np.full((len(x), self.vocab), 0.01, dtype=np.float32)
            lengths = []
            for row, context in enumerate(self.contexts):
                chosen = 0
                for length in ORDERS:
                    if length > self.seen or length > len(context):
                        continue
                    key = tuple(context[-length:])
                    if key in self.cache:
                        for symbol, count in self.cache[key].items():
                            prior[row, symbol] += count
                        chosen = length
                        break
                lengths.append(chosen)
            scale = self.strength[lengths].clamp(0, 2)[:, None]
            logits = logits + scale * torch.from_numpy(prior).log()
        return logits, state

    def observe(self, targets, mask):
        # Все новые символы уже закодированы/восстановлены. Будущих байтов здесь нет.
        if self.memory:
            for context, target, active in zip(self.contexts, targets, mask):
                if active:
                    for length in ORDERS:
                        if length <= self.seen and length <= len(context):
                            counts = self.cache.setdefault(tuple(context[-length:]), {})
                            counts[target] = counts.get(target, 0) + 1
        self.seen += 1


def frequencies(probabilities):
    counts = (probabilities * FREQ_SCALE + 1.0).astype(np.int64)
    return np.cumsum(np.maximum(counts, 1), dtype=np.int64)


def process(data, vocab, coder, compress, config, progress=False):
    length = len(data)
    if not length:
        if compress:
            coder.finish()
        return
    configure_cpu(config['seed'])
    batch = min(config['batch'], length)
    split = (length + batch - 1) // batch
    model = ByteModel(vocab, config['embedding'], config['hidden'], config['memory'])
    optimizer = torch.optim.Adam(model.parameters(), lr=0.005,
                                 betas=(0.0, 0.9999), eps=1e-5)

    def symbol(index, freq):
        if index >= length:
            return 0
        if compress:
            value = int(data[index])
            coder.write(freq, value)
        else:
            value = coder.read(freq)
            data[index] = value
        return value

    uniform = frequencies(np.full(vocab, 1.0 / vocab))
    starts = [symbol(i * split, uniform) for i in range(batch)]
    x = torch.tensor(starts, dtype=torch.long).view(batch, 1)
    x = x.repeat(1, config['sequence'])
    state = (torch.zeros(1, batch, config['hidden']),
             torch.zeros(1, batch, config['hidden']),
             torch.zeros(1, batch, config['hidden'] // 4))
    training_steps = split - 1
    report_every = max(1, (training_steps + 99) // 100)
    if progress:
        print(f"  Model: LSTM({config['hidden']}) + GRU({config['hidden'] // 4})", flush=True)
        print(f"  Online training: {training_steps} steps, batch={batch}", flush=True)
    for pos in range(1, split):
        lr = 0.0001 + (0.005 - 0.0001) * (1.0 - (pos - 1) / split)
        optimizer.param_groups[0]['lr'] = lr
        optimizer.zero_grad(set_to_none=True)
        logits, state = model(x, state)
        probabilities = torch.softmax(logits, dim=1)
        detached = probabilities.detach().numpy()
        targets = [symbol(pos + i * split, frequencies(detached[i]))
                   for i in range(batch)]
        mask = [pos + i * split < length for i in range(batch)]
        target = torch.tensor(targets, dtype=torch.long)
        selected = probabilities.gather(1, target[:, None]).flatten().clamp(1e-7, 1.0)
        loss = (-selected.log() * torch.tensor(mask)).sum()
        auxiliary = torch.nn.functional.cross_entropy(model.base_logits, target, reduction='none')
        if config['auxiliary']:
            loss = loss + 0.5 * (auxiliary * torch.tensor(mask)).sum()
        loss.backward()
        nn.utils.clip_grad_norm_(model.parameters(), 3.0)
        optimizer.step()
        model.observe(targets, mask)
        state = tuple(value.detach() for value in state)
        x = torch.cat((x[:, 1:], target[:, None]), dim=1)
        if progress and (pos == 1 or pos % report_every == 0 or pos == training_steps):
            percent = 100.0 * pos / training_steps
            mean_loss = loss.item() / sum(mask)
            print(f"  {'encode' if compress else 'decode'}: step {pos}/{training_steps}"
                  f" | {percent:6.2f}% | loss={mean_loss:.4f}", flush=True)
    if compress:
        coder.finish()
