# models

`scripts/fetch_models.sh` downloads three uncensored Q4_K_M GGUFs here:

| alias | file | size |
|---|---|---|
| `qwen17` | `mlabonne_Qwen3-1.7B-abliterated-Q4_K_M.gguf` | 1.11 GB |
| `phi4` | `Phi-4-mini-instruct-abliterated.Q4_K_M.gguf` | 2.49 GB |
| `qwen35` | `Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf` | 2.71 GB |

The script resumes partial files and verifies the Hugging Face SHA-256. Models
are not committed.
