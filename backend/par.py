

import asyncio
from link import link_chunks_to_date

from src.main import create_graph_database_connection, extract_graph_from_file_local_file, extract_graph_from_web_page
import time
import gc
import json
import os
from datetime import datetime
import re


from src.logger import CustomLogger
from datetime import datetime, timezone
from langchain_neo4j import Neo4jGraph
from src.shared.constants import (BUCKET_UPLOAD,BUCKET_FAILED_FILE, PROJECT_ID, QUERY_TO_GET_CHUNKS, 
                                  QUERY_TO_DELETE_EXISTING_ENTITIES, 
                                  QUERY_TO_GET_LAST_PROCESSED_CHUNK_POSITION,
                                  QUERY_TO_GET_LAST_PROCESSED_CHUNK_WITHOUT_ENTITY,
                                  START_FROM_BEGINNING,
                                  START_FROM_LAST_PROCESSED_POSITION,
                                  DELETE_ENTITIES_AND_START_FROM_BEGINNING,
                                  QUERY_TO_GET_NODES_AND_RELATIONS_OF_A_DOCUMENT)
from src.shared.schema_extraction import schema_extraction_from_text
from dotenv import load_dotenv
from datetime import datetime
import logging
from src.create_chunks import CreateChunksofDocument
from src.graphDB_dataAccess import graphDBdataAccess
from src.document_sources.local_file import get_documents_from_file_by_path
from src.entities.source_node import sourceNode
from src.llm import get_graph_from_llm
from src.document_sources.gcs_bucket import *
from src.document_sources.s3_bucket import *
from src.document_sources.wikipedia import *
from src.document_sources.youtube import *
from src.shared.common_fn import *
from src.make_relationships import *
from src.document_sources.web_pages import *
from src.graph_query import get_graphDB_driver
import re
from langchain_community.document_loaders import WikipediaLoader, WebBaseLoader
import warnings
import sys
import shutil
import urllib.parse
import json
from src.shared.llm_graph_builder_exception import LLMGraphBuilderException
import os

logger = CustomLogger()

# --- Variables à définir selon ton cas ---

database = "neo4j"
model = "openai_gpt_4o_mini"  # Ou 'gpt-4', 'gpt-3.5-turbo', etc.
file_name = "hamza.txt"
source_type = "local file"  # Ou 'web-url', 's3 bucket', etc.
allowedNodes = ""
allowedRelationship = ""
token_chunk_size = 250
chunk_overlap = 50
chunks_to_combine = 2
retry_condition = None
additional_instructions = None

source_url = None
wiki_query = None
language = "en"
email = "user@example.com"
aws_access_key_id = None
aws_secret_access_key = None
gcs_bucket_name = None
gcs_project_id = None
gcs_bucket_folder = None
gcs_blob_filename = None
access_token = None
MERGED_DIR = os.path.join(os.path.dirname(__file__), "merged_files")

# Semaphore pour limiter le nombre de tâches simultanées

semaphore = asyncio.Semaphore(10)  # Ajuste selon ta RAM et charge Neo4j


def sanitize_filename(filename):
    filename = os.path.basename(filename)
    filename = os.path.normpath(filename)
    return filename


def validate_file_path(directory, filename):
    file_path = os.path.join(directory, filename)
    abs_directory = os.path.abspath(directory)
    abs_file_path = os.path.abspath(file_path)
    if not abs_file_path.startswith(abs_directory):
        raise ValueError("Invalid file path")
    return abs_file_path


def lire_dictionnaire(mapping_path):
    try:
        with open(mapping_path, 'r', encoding='utf-8') as f:
            url_index_mapping = json.load(f)
        print("✅ Dictionnaire chargé avec succès.")
        return url_index_mapping
    except Exception as e:
        print(f"❌ Erreur lors de la lecture du dictionnaire : {e}")
        return {}


async def process_file(file_name, graphDb_data_Access, keys):
    async with semaphore:
        try:
            print(f"\n📄 Traitement du fichier : {file_name}")

            file_name_sanitized = sanitize_filename(file_name)
            date_value, key = file_name_sanitized.split('@')
            indexe = key.split(".")[0]
            url_article = keys.get(indexe, "")

            merged_file_path_validated = validate_file_path(MERGED_DIR, file_name_sanitized)
            file_name_sanitized = file_name_sanitized.split('.')[0]

            graphDb_data_Access.update_exception_db(file_name_sanitized)

            start_time = time.time()
            uri_latency, result = await extract_graph_from_file_local_file(
                uri, userName, password, database, model,
                merged_file_path_validated, file_name_sanitized,
                allowedNodes, allowedRelationship,
                token_chunk_size, chunk_overlap, chunks_to_combine,
                retry_condition, additional_instructions
            )

            extract_api_time = time.time() - start_time

            count_response = graphDb_data_Access.update_node_relationship_count(file_name_sanitized)
            if count_response:
                result.update({
                    'chunkNodeCount': count_response[file_name_sanitized].get('chunkNodeCount', "0"),
                    'chunkRelCount': count_response[file_name_sanitized].get('chunkRelCount', "0"),
                    'entityNodeCount': count_response[file_name_sanitized].get('entityNodeCount', "0"),
                    'entityEntityRelCount': count_response[file_name_sanitized].get('entityEntityRelCount', "0"),
                    'communityNodeCount': count_response[file_name_sanitized].get('communityNodeCount', "0"),
                    'communityRelCount': count_response[file_name_sanitized].get('communityRelCount', "0"),
                    'nodeCount': count_response[file_name_sanitized].get('nodeCount', "0"),
                    'relationshipCount': count_response[file_name_sanitized].get('relationshipCount', "0")
                })

            result.update({
                'db_url': uri,
                'api_name': 'extract',
                'source_url': source_url,
                'wiki_query': wiki_query,
                'source_type': source_type,
                'logging_time': formatted_time(datetime.now(timezone.utc)),
                'elapsed_api_time': f'{extract_api_time:.2f}',
                'userName': userName,
                'database': database,
                'email': email
            })

            logger.log_struct(result, "INFO")
            print("✅ Extraction terminée pour :", file_name)

            link_chunks_to_date(uri, userName, password, file_name_sanitized, url_article)

        except LLMGraphBuilderException as e:
            logging.error(f"❌ LLMGraphBuilderException pour {file_name}: {e}")
        except Exception as e:
            logging.exception(f"❌ Erreur inattendue pour {file_name}: {e}")
        finally:
            gc.collect()


async def create(graphDb_data_Access, keys):
    try:
        start_time_total = time.time()

        tasks = [
            process_file(file_name, graphDb_data_Access, keys)
            for file_name in os.listdir(MERGED_DIR)
            if file_name.endswith(".txt")
        ]

        await asyncio.gather(*tasks)

        total_time = time.time() - start_time_total
        print(f"\n✅ Tous les fichiers traités. Temps total : {total_time:.2f} sec")

    except Exception as e:
        logging.exception(f"🚨 Erreur critique en dehors de la boucle : {e}")