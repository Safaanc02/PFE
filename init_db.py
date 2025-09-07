from database import Base, engine
import models

print("✅ Création de la base...")
Base.metadata.create_all(bind=engine)
