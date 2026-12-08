# Architecture

<!-- Fill in after the requirements and first ADRs are done -->

## 1. Overview

<!-- One paragraph: main parts and how they fit together -->

## 2. System context (C4 Level 1)

<!-- Who uses the system and which external systems it depends on -->

```mermaid
flowchart LR
    user[User] --> tdp[Transit Delay Predictor]
    tdp --> entur[Entur API]
```

## 3. Containers (C4 Level 2)

<!-- Separately running parts: services, jobs, databases -->

```mermaid
flowchart LR
```

## 4. Components

<!-- One row per component; "Decided in" links to an ADR -->

| Component | Responsibility | Talks to | Decided in |
|---|---|---|---|
| | | | |

## 5. Data flow

1. <!-- Where data enters the system -->
2. <!-- How it is stored and transformed -->
3. <!-- How a prediction reaches the user -->

## 6. Data model

<!-- Main tables or entities, keys and relationships -->

## 7. Interfaces

<!-- API contracts: AI must not change these without an ADR -->

## 8. Known limitations

<!-- What breaks or is inaccurate, and when -->
