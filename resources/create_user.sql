CREATE USER 'brager'@'localhost' IDENTIFIED VIA caching_sha2_password USING PASSWORD('password123');
GRANT ALL PRIVILEGES ON `ht\_boiler`.* TO 'brager'@'localhost' WITH GRANT OPTION;