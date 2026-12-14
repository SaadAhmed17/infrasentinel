# LSTM anomaly detection

The LSTM autoencoder learned what normal metric patterns look like for the servers. An anomaly incident means a server's recent readings were reconstructed badly: the reconstruction error was above the model's threshold. It flags unusual combinations or trends, not one metric over a fixed limit. Anomaly incidents are resolved automatically when the readings look normal again.

## Check

- Open the incident and compare the reconstruction error with the threshold: far above is more unusual than just above.
- Look at the server's metrics around that time: which values changed (CPU, memory, disk, network, load), and together or alone?
- Check for a known cause first: a backup, a deployment, a load test or a restart often looks unusual to the model.
- Check for related incidents on the same server, such as high resource usage, SSH failures or privileged access, at about the same time.

## Contain

- If the cause is known and harmless, no action is needed; note it.
- If the pattern matches an attack or a fault (for example high network traffic with no known job), continue with the runbook for that problem.

## Resolve and record

- The incident resolves itself when the readings return to normal; set it to RESOLVED yourself once the cause is understood.
- Record the cause. Repeated false alarms from a regular job are useful feedback for the model's threshold.
