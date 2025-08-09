from neo4j import GraphDatabase



# Paramètres
fileName = "01-01-2025.txt"
date_value = "01-01-2025"

import logging
from neo4j import GraphDatabase, exceptions

# Configuration du logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def link_chunks_to_date(uri, user, password, fileName, date_value):
    logging.info("Connexion à la base de données Neo4j...")
    try:
        driver = GraphDatabase.driver(uri, auth=(user, password))
        with driver.session() as session:
            logging.info(f"Lancement de la transaction pour lier les chunks du fichier '{fileName}' à la date '{date_value}'")
            session.write_transaction(create_date_and_link_chunks, fileName, date_value)
            logging.info("Transaction terminée avec succès.")
        driver.close()
        logging.info("Connexion fermée.")
    except exceptions.Neo4jError as e:
        logging.error(f"Erreur Neo4j : {e}")
    except Exception as e:
        logging.error(f"Erreur générale : {e}")


def create_date_and_link_chunks(tx, fileName, date_value):
    logging.info("Création de la date et liaison avec les chunks...")
    query = """
    MERGE (d:Source {value: $date_value})
    WITH d
    MATCH (c:Chunk)
    WHERE c.fileName = $fileName
    MERGE (c)-[:PUBLISHED_ON]->(d)
    """
    logging.debug(f"Requête Cypher : {query}")
    tx.run(query, fileName=fileName, date_value=date_value)
    logging.info("Requête exécutée avec succès.")


