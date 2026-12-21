# G40 · Lokal prøve af krypteret snapshot

Kør `python -m portal.container.backup_probe` fra repositoryets rod med
Portals testafhængigheder. Prøven opretter selv den fiktive database med
126 personer, seks grupper og 180 kort. Den åbner ikke en eksisterende
installation og tager ikke imod filstier.

Prøven laver et SQLite-snapshot, krypterer det med en frisk separat nøgle
og dekrypterer til en ny, midlertidig database i hukommelsen. Databasens
identitet, skemaversion og hele det varige indhold (tabeller, rækker og
indekser) sammenlignes. Prøven kontrollerer også fremmednøgler og at en
fiktiv, midlertidig markør ikke indgår i sikkerhedskopien.
Kommandoen viser kun antal og en kontrolsum for den krypterede pakke.
Nøgle, pakke og gendannet database gemmes ikke.

Dette beviser ikke drift, gendannelse på HAOS, nøgleopbevaring, udskiftning
af nøgler, tilbagekaldt adgang eller sikker genoptagelse af synkronisering.
Den fysiske HAOS-prøve og beslutningen om en separat backupplacering
udestår. Brug ikke prøven til virkelige data.
