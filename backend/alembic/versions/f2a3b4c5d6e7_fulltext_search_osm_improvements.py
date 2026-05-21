"""Full-text search and OSM improvements

Revision ID: f2a3b4c5d6e7
Revises: e7f8a9b0c1d2
Create Date: 2026-05-19

Améliore la recherche de lieux avec:
- Extension pg_trgm pour recherche fuzzy
- Index full-text sur contributions
- Index améliorés sur osm_features
- Colonne search_vector pour recherche rapide
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = 'f2a3b4c5d6e7'
down_revision = 'e7f8a9b0c1d2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Skip pg_trgm and unaccent extensions for now - not available in PostgreSQL 15 Alpine
    # TODO: Enable when using PostGIS-enabled PostgreSQL image
    
    # ============================================================
    # INDEX OSM_FEATURES
    # ============================================================
    
    # Index unique sur osm_id + osm_type (remplace l'ancien index sur osm_id seul)
    op.execute("DROP INDEX IF EXISTS ix_osm_features_osm_id")
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ix_osm_features_osm_id_type 
        ON osm_features (osm_id, osm_type)
    """)
    
    # Skip trigram index on name (requires pg_trgm)
    
    # Index sur catégorie primaire (JSONB)
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_osm_features_category 
        ON osm_features USING btree ((tags->>'_category_primary'))
    """)
    
    # Index sur layer
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_osm_features_layer 
        ON osm_features (layer)
    """)
    
    # Colonne updated_at si elle n'existe pas
    op.execute("""
        ALTER TABLE osm_features 
        ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW()
    """)
    
    # ============================================================
    # TABLE PLACES_SEARCH_STATS (tracking popularité)
    # ============================================================
    
    op.execute("""
        CREATE TABLE IF NOT EXISTS place_search_stats (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            place_type VARCHAR(20) NOT NULL,
            place_id VARCHAR(100) NOT NULL,
            search_count INTEGER DEFAULT 0,
            selection_count INTEGER DEFAULT 0,
            last_searched_at TIMESTAMPTZ,
            last_selected_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            UNIQUE(place_type, place_id)
        )
    """)
    
    # Index pour tri par popularité
    op.execute("""
        CREATE INDEX IF NOT EXISTS idx_place_search_stats_popularity 
        ON place_search_stats (selection_count DESC, search_count DESC)
    """)


def downgrade() -> None:
    # Supprimer table stats
    op.execute("DROP TABLE IF EXISTS place_search_stats")
    
    # Supprimer trigger et fonction
    op.execute("DROP TRIGGER IF EXISTS trig_contribution_search_update ON contributions")
    op.execute("DROP FUNCTION IF EXISTS update_contribution_search_vector")
    
    # Supprimer colonne search_vector
    op.execute("ALTER TABLE contributions DROP COLUMN IF EXISTS search_vector")
    
    # Supprimer index contributions
    op.execute("DROP INDEX IF EXISTS idx_contributions_search_vector")
    op.execute("DROP INDEX IF EXISTS idx_contributions_title_trgm")
    
    # Supprimer index osm_features
    op.execute("DROP INDEX IF EXISTS idx_osm_features_name_trgm")
    op.execute("DROP INDEX IF EXISTS idx_osm_features_category")
    
    # Supprimer colonne updated_at
    op.execute("ALTER TABLE osm_features DROP COLUMN IF EXISTS updated_at")
