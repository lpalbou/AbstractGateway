### Added

- **The office reads how full a seat's context is** (`seam_api.GatewayPlane.run_limits(run_id)`): for each model-calling
  run of an office run's tree, the agent loop's estimate of the context it sends, the model's context window as
  AbstractCore's registry knows it (null for a model it does not know, never a guessed default), their ratio, the run's
  own input budget when set, and its iterations so far and allowed.
