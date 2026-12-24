"""Create a fixed-shape ONNX graph from the verified model, locally."""

import warnings
import torch
from torch import nn


class InputSource(nn.Module):
    def forward(self, source, upp):
        return source, None, None


class VoiceGraph(nn.Module):
    def __init__(self, model, length):
        super().__init__()
        self.m = model
        self.length = length
        self.m.dec.m_source = InputSource()
        self.register_buffer("speaker", model.emb_g.weight[0:1].detach().unsqueeze(2))

    def forward(self, features, pitch, noise, source):
        head = 64 - self.length
        start = max(0, head - 24)
        mean, logs, mask = self.m.enc_p(features, pitch, torch.tensor([64]), start)
        z = (mean + torch.exp(logs) * noise * 0.66666) * mask
        z = self.m.flow(z, mask, g=self.speaker, reverse=True)
        return self.m.dec((z * mask)[:, :, -self.length :], source, g=self.speaker)


def export(net, length, rate, output):
    graph = VoiceGraph(net, length).eval()
    inputs = (
        torch.zeros(1, 64, 768),
        torch.ones(1, 64, dtype=torch.long),
        torch.zeros(1, 192, min(64, length + 24)),
        torch.zeros(1, rate * length // 100, 1),
    )
    with torch.inference_mode(), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        torch.onnx.export(
            graph,
            inputs,
            str(output),
            input_names=["features", "pitch", "noise", "source"],
            output_names=["samples"],
            opset_version=17,
            dynamo=False,
        )
