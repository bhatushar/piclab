PRAGMA foreign_keys=OFF;

CREATE TABLE AlbumRoots (
    id INTEGER PRIMARY KEY,
    label TEXT,
    status INTEGER NOT NULL,
    type INTEGER NOT NULL,
    identifier TEXT,
    specificPath TEXT,
    caseSensitivity INTEGER,
    UNIQUE(identifier, specificPath)
);
CREATE TABLE Albums (
    id INTEGER PRIMARY KEY,
    albumRoot INTEGER NOT NULL,
    relativePath TEXT NOT NULL,
    date DATE,
    caption TEXT,
    collection TEXT,
    icon INTEGER,
    modificationDate DATETIME,
    UNIQUE(albumRoot, relativePath)
);
CREATE TABLE Images (
    id INTEGER PRIMARY KEY,
    album INTEGER,
    name TEXT NOT NULL,
    status INTEGER NOT NULL,
    category INTEGER NOT NULL,
    modificationDate DATETIME,
    fileSize INTEGER,
    uniqueHash TEXT,
    manualOrder INTEGER,
    UNIQUE(album, name)
);
CREATE TABLE ImageInformation (
    imageid INTEGER PRIMARY KEY,
    rating INTEGER,
    creationDate DATETIME,
    digitizationDate DATETIME,
    orientation INTEGER,
    width INTEGER,
    height INTEGER,
    format TEXT,
    colorDepth INTEGER,
    colorModel INTEGER,
    timeZone INTEGER
);
CREATE TABLE ImagePositions (
    imageid INTEGER PRIMARY KEY,
    latitude TEXT,
    latitudeNumber REAL,
    longitude TEXT,
    longitudeNumber REAL,
    altitude REAL,
    orientation REAL,
    tilt REAL,
    roll REAL,
    accuracy REAL,
    description TEXT
);
CREATE TABLE ImageComments (
    id INTEGER PRIMARY KEY,
    imageid INTEGER,
    type INTEGER,
    language TEXT,
    author TEXT,
    date DATETIME,
    comment TEXT,
    UNIQUE(imageid, type, language, author)
);
CREATE TABLE Tags (
    id INTEGER PRIMARY KEY,
    pid INTEGER,
    name TEXT NOT NULL,
    icon INTEGER,
    iconkde TEXT,
    UNIQUE(name, pid)
);
CREATE TABLE TagsTree (id INTEGER NOT NULL, pid INTEGER NOT NULL, UNIQUE(id, pid));
CREATE TABLE ImageTags (imageid INTEGER NOT NULL, tagid INTEGER NOT NULL, UNIQUE(imageid, tagid));
CREATE TABLE TagProperties (tagid INTEGER, property TEXT, value TEXT);
CREATE TABLE Settings (keyword TEXT NOT NULL UNIQUE, value TEXT);

INSERT INTO Settings VALUES ('DBVersion', '17');

INSERT INTO AlbumRoots VALUES
    (1, 'workspace', 0, 1, 'volumeid:test', '{{ROOT}}', 0);
INSERT INTO Albums VALUES
    (1, 1, '/', '2026-01-01', NULL, NULL, NULL, '2026-01-01T00:00:00.000'),
    (2, 1, '/trips/Goa', '2026-01-02', NULL, NULL, NULL, '2026-01-02T00:00:00.000');

INSERT INTO Images VALUES
    (1, 1, 'photo.jpg', 1, 1, '2026-01-02T03:04:06.000', 100, 'h1', NULL),
    (2, 2, 'clip.mp4', 1, 2, '2026-01-03T04:05:06.000', 200, 'h2', NULL),
    (3, NULL, 'trashed.jpg', 3, 1, '2025-01-01T00:00:00.000', 300, 'h3', NULL),
    (4, 1, 'aware.jpg', 1, 1, '2026-01-04T05:06:08.000', 400, 'h4', NULL),
    (5, 1, 'nodate.jpg', 1, 1, '2026-01-05T06:07:08.000', 500, 'h5', NULL);

INSERT INTO ImageInformation VALUES
    (1, -1, '2026-01-02T03:04:05.000', '2026-01-02T03:04:05.000', 1, 10, 10, 'JPEG', 8, 1, NULL),
    (2, -1, '2026-01-03T04:05:06.000', '2026-01-03T04:05:06.000', 1, 10, 10, 'MP4', 8, 1, NULL),
    (3, -1, '2025-01-01T00:00:00.000', NULL, 1, 10, 10, 'JPEG', 8, 1, NULL),
    (4, -1, '2026-01-04T05:06:07+05:30', NULL, 1, 10, 10, 'JPEG', 8, 1, NULL);

INSERT INTO ImagePositions VALUES
    (1, '17,26.88504003N', 17.4480840004815, '78,23.13697799E', 78.3856162998411,
     526.0, NULL, NULL, NULL, NULL, NULL),
    (2, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);

INSERT INTO ImageComments VALUES
    (1, 1, 1, 'x-default', '', NULL, 'desc'),
    (2, 1, 3, 'x-default', '', NULL, 'title'),
    (3, 1, 2, 'x-default', '', NULL, 'headline'),
    (4, 2, 1, 'fr', '', NULL, 'bonjour'),
    (5, 2, 1, 'x-default', '', NULL, 'hello');

INSERT INTO Tags VALUES
    (1, 0, '_Digikam_Internal_Tags_', NULL, NULL),
    (10, 1, 'Color Label None', NULL, NULL),
    (11, 10, 'Internal Child', NULL, NULL),
    (4, 0, 'People', NULL, NULL),
    (5, 4, 'Tushar Bhatt', NULL, NULL),
    (6, 4, 'Shruti Sachan', NULL, NULL),
    (29, 0, 'Album', NULL, NULL),
    (30, 29, 'Trip', NULL, NULL);

INSERT INTO TagProperties VALUES
    (1, 'internalTag', NULL),
    (10, 'internalTag', NULL);

INSERT INTO TagsTree VALUES
    (1,0),(10,0),(10,1),(11,0),(11,10),(11,1),
    (4,0),(5,0),(5,4),(6,0),(6,4),(29,0),(30,0),(30,29);

INSERT INTO ImageTags VALUES
    (1,5),(1,10),(1,11),(2,5),(3,6),(4,30),(5,4);
