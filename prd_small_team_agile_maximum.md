# PRD : Plateforme de Mobilité Intelligente au Bénin - Agilité Maximale (Petite Équipe IA)

**Date:** 16 Avril 2026
**Version:** 1.0
**Auteur:** Manus AI

## 1. Introduction

Ce document décrit les exigences produit pour une plateforme de mobilité intelligente au Bénin, optimisée pour une petite équipe de développeurs IA disposant d'un mois. L'objectif est de livrer un Produit Minimum Viable (MVP) fonctionnel et impactant, en tirant parti des GPU H200 pour l'inférence rapide, des LLMs pour l'intelligence contextuelle et du TTS Fon pour l'accessibilité, sans nécessiter d'entraînement de modèles massifs à partir de zéro. L'accent est mis sur l'agilité, l'intégration intelligente d'APIs et la valorisation du crowdsourcing.

## 2. Vision du Produit

Fournir une plateforme de cartographie et de routage intelligente, hyper-locale et accessible, qui permet aux citoyens de Cotonou de naviguer efficacement et de contribuer activement à l'enrichissement des données géospatiales. La solution s'appuiera sur OpenStreetMap et l'intelligence artificielle pour combler les lacunes des cartes existantes et offrir une expérience utilisateur native en langue Fon.

## 3. Objectifs et KPIs

| Objectif Stratégique | Indicateur Clé de Performance (KPI) | Cible (1 mois) |
| :------------------- | :--------------------------------- | :------------- |
| **Pertinence Locale** | % de ruelles et voies informelles cartographiées (vs. Google Maps) | > 50% |
| **Précision du Routage** | % de satisfaction des utilisateurs sur les itinéraires proposés | > 70% |
| **Engagement Utilisateur** | Nombre de signalements utilisateurs par jour | > 100 |
| **Accessibilité Vocale** | Taux d'utilisation de l'assistant vocal Fon | > 30% |
| **Déploiement Agile** | Livraison du MVP fonctionnel dans les délais | 100% |

## 4. Fonctionnalités Clés (High-Level)

1.  **Cartographie Hyper-Locale (OSM) :** Affichage d'une carte basée sur OpenStreetMap, enrichie par des données locales.
2.  **Routage Intelligent :** Calcul d'itinéraires prenant en compte les conditions terrain dynamiques et les préférences utilisateur.
3.  **Assistant Vocal en Fon :** Interaction vocale bidirectionnelle en langue Fon pour la navigation et les signalements.
4.  **Contribution Citoyenne Simplifiée :** Outils pour signaler des incidents via voix ou photo.
5.  **Alertes et Notifications :** Informations en temps réel sur les conditions routières.

## 5. Spécifications Fonctionnelles Détaillées

### 5.1. Cartographie Hyper-Locale et Souveraine
*   **Fond de Carte OSM :** Utilisation de tuiles OpenStreetMap pour le rendu cartographique de base. Importation d'un extrait OSM de Cotonou dans PostGIS.
*   **Enrichissement par Crowdsourcing :** Les signalements utilisateurs (voix, photos) sont traités par l'IA pour enrichir les données OSM existantes ou créer de nouvelles entités (ruelles, obstacles temporaires, état des routes).
*   **Visualisation des Données Enrichies :** Affichage des couches d'informations dynamiques (zones inondées, embouteillages, points d'intérêt informels) sur la carte.

### 5.2. Routage Intelligent et Adaptatif
*   **Calcul d'Itinéraires :** Routage pour différents types de véhicules (zémidjan, voiture, piéton) en utilisant les données PostGIS enrichies.
*   **Prise en Compte des Conditions Dynamiques :** Intégration des signalements utilisateurs et des prévisions météo pour ajuster les itinéraires en temps réel (ex: éviter une ruelle inondée).
*   **Routage Contextuel Simple :** Possibilité de spécifier des préférences de base (ex: éviter les routes non goudronnées si possible).

### 5.3. Assistant Vocal Multimodal en Fon
*   **Reconnaissance Vocale (STT) Fon :** Intégration d'une API STT (ex: Google Cloud Speech-to-Text, ou un modèle open-source léger fine-tuné) capable de transcrire le Fon. Priorité à la précision pour les termes géographiques et de mobilité.
*   **Synthèse Vocale (TTS) Fon :** Intégration d'une API TTS (ex: Google Cloud Text-to-Speech, ou un modèle open-source léger fine-tuné) pour générer des réponses vocales naturelles en Fon.
*   **Compréhension du Langage Naturel (NLU) :** Utilisation d'un LLM (via API, ex: GPT-4o, Claude) pour interpréter les requêtes vocales en Fon, extraire les intentions et les entités (lieux, types de signalements, préférences de routage).
*   **Guidage Vocal :** Fournir des instructions de navigation et des informations sur les conditions routières en temps réel via TTS Fon.

### 5.4. Contribution Citoyenne Simplifiée
*   **Signalement Vocal :** Les utilisateurs peuvent enregistrer un message vocal en Fon pour signaler un problème (ex: "La ruelle X est inondée").
*   **Signalement Photo :** Possibilité de prendre une photo d'un obstacle ou d'une condition routière. La photo est envoyée à un LLM multimodal (via API) pour une analyse "Zero-Shot" (ex: Claude Vision API, GPT-4o Vision) qui en extrait des informations structurées (ex: "obstacle", "type d'obstacle", "état de la route").
*   **Partage de Position GPS :** Les utilisateurs peuvent partager leur position actuelle pour signaler un événement ou pour améliorer la précision des données de trafic.

### 5.5. Alertes et Notifications
*   **Alertes Contextuelles :** Notifications push ou vocales (via TTS Fon) pour informer les utilisateurs des conditions routières importantes (embouteillages, zones inondées, accidents) sur leur itinéraire ou dans leur zone d'intérêt.

## 6. Architecture Technique Simplifiée

L'architecture est conçue pour être légère, agile et maximiser l'utilisation des services managés et des APIs externes afin de réduire la charge de développement et de maintenance pour une petite équipe.

### 6.1. Couche d'Ingestion de Données
*   **API Gateway (FastAPI) :** Point d'entrée unique pour l'application mobile. Gère l'authentification et la validation des requêtes. Les données (signalements, photos, voix) sont directement traitées ou envoyées à des services cloud.
*   **Services Cloud de Messagerie (ex: AWS SQS/SNS, Google Cloud Pub/Sub) :** Pour gérer les files d'attente de messages asynchrones (ex: traitement des photos, transcriptions vocales) sans Kafka.

### 6.2. Couche de Traitement et d'Analyse IA (GPU H200 pour l'Inférence)
*   **Microservices Python Légers (Serverless/Faas) :** Déployés en tant que fonctions serverless (ex: AWS Lambda, Google Cloud Functions) pour une scalabilité automatique et une gestion simplifiée.
    *   **`image-analyzer` :** Déclenché par l'upload de photos. Envoie l'image à un LLM multimodal via API. Les **GPU H200** peuvent être utilisés pour l'inférence locale si un modèle léger est déployé, ou pour accélérer le traitement des réponses des APIs externes si nécessaire.
    *   **`voice-processor` :** Déclenché par l'upload d'enregistrements vocaux. Utilise une API STT pour transcrire. Envoie le texte à un LLM via API pour l'extraction d'informations. Utilise une API TTS pour générer des réponses vocales. Les **GPU H200** peuvent accélérer les étapes d'inférence si des modèles open-source sont utilisés localement.
    *   **`routing-logic` :** Intègre les données PostGIS et les informations dynamiques pour calculer les itinéraires. Peut utiliser un LLM via API pour des requêtes de routage complexes.

### 6.3. Couche de Stockage Géospatial
*   **PostgreSQL/PostGIS (Service Managé) :** Base de données principale pour les données OSM importées, les données enrichies par crowdsourcing, et les profils utilisateurs. Utilisation d'un service managé (ex: AWS RDS, Google Cloud SQL) pour réduire la charge opérationnelle.
*   **Redis (Service Managé) :** Cache pour les données fréquemment accédées (tuiles cartographiques, sessions).

### 6.4. Couche de Services API et Diffusion
*   **FastAPI :** Pour les APIs de routage, de cartographie et de gestion des signalements.
*   **WebSockets (via API Gateway ou service managé) :** Pour les alertes et notifications en temps réel.

## 7. Intégration des Ressources Clés

| Ressource | Rôle dans le Projet | Intégration Technique |
| :-------- | :------------------ | :-------------------- |
| **GPU H200** | Accélération de l'inférence des modèles de Vision, NLP, TTS/STT si des modèles open-source sont utilisés localement ou pour des traitements spécifiques. | Déploiement de microservices légers sur des instances avec GPU H200 pour l'inférence. Utilisation de frameworks optimisés pour GPU. |
| **LLMs** | Compréhension du langage naturel (NLU) en Fon, extraction d'entités, analyse d'images (multimodal). | Utilisation d'APIs de LLMs multimodaux (ex: Claude Vision, GPT-4o) pour l'analyse d'images et de texte. Fine-tuning léger de LLMs open-source si des corpus Fon sont disponibles et si la performance/coût des APIs est un problème. |
| **TTS/STT Fon** | Reconnaissance et synthèse vocale en langue Fon pour l'accessibilité et l'interaction naturelle. | Utilisation d'APIs de services cloud (ex: Google Cloud Speech-to-Text/Text-to-Speech) avec support du Fon. Si non disponible ou trop coûteux, intégration de modèles open-source légers fine-tunés. |
| **OpenStreetMap** | Fondation cartographique ouverte et collaborative, source de données géospatiales de base. | Importation des données OSM dans PostGIS. Utilisation de MapLibre GL pour le rendu côté client. |

## 8. Stratégie de Déploiement et Opérations

*   **Environnement Cloud :** Privilégier les services cloud managés (Serverless, PaaS) pour minimiser la gestion de l'infrastructure.
*   **CI/CD Simple :** Mise en place d'une chaîne CI/CD légère (ex: GitHub Actions) pour automatiser les déploiements des fonctions serverless et des microservices.
*   **Monitoring Basique :** Utilisation des outils de monitoring natifs des plateformes cloud.

## 9. Risques et Atténuations

| Risque | Atténuation |
| :----- | :---------- |
| **Coût des APIs LLM/Vision/TTS/STT** | Prioriser les APIs gratuites ou à faible coût. Explorer les modèles open-source légers pour un déploiement local sur H200 si les coûts deviennent prohibitifs. |
| **Qualité des APIs STT/TTS Fon** | Tester plusieurs APIs et modèles open-source. Collecter un petit corpus de données Fon pour un fine-tuning rapide si nécessaire. |
| **Dépendance aux services tiers** | Mettre en place des mécanismes de fallback et de gestion des erreurs pour les APIs externes. |
| **Engagement de la communauté pour le crowdsourcing** | Gamification, récompenses, communication claire sur l'impact des contributions. |

## 10. Prochaines Étapes (1 mois)

*   **Semaine 1 :** Mise en place de l'infrastructure de base (PostGIS managé, API Gateway). Importation des données OSM. Développement de l'application mobile (React Native) avec MapLibre GL et affichage de la carte de base.
*   **Semaine 2 :** Intégration des APIs STT/TTS Fon et LLM pour l'assistant vocal. Développement de la fonctionnalité de signalement vocal.
*   **Semaine 3 :** Intégration de l'API LLM multimodal pour l'analyse de photos. Développement de la fonctionnalité de signalement photo. Implémentation du routage intelligent de base.
*   **Semaine 4 :** Intégration des alertes et notifications. Tests d'intégration et de performance. Préparation de la démo du MVP.

## Références

[1] Dossier_Mobilite_Cartographie_Benin.docx - Dossier de Projet
[2] [Pourquoi migrer de Google Maps vers OpenStreetMap ? - IRCF](https://ircf.fr/actualites/pourquoi-migrer-de-google-maps-vers-openstreetmap/)
[3] [Participatory Mapping with OpenStreetMap in Benin and Beyond](https://thewaterchannel.tv/thewaterblog/participatory-mapping-with-openstreetmap-in-benin-et-au-dela/)
[4] [Mettre un quartier sur la carte : Cartographie participative ...](https://www.researchgate.net/publication/332842169_Mettre_un_quartier_sur_la_carte_Cartographie_participative_et_innovation_numerique_a_Cotonou_Benin)
