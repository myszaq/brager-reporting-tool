CREATE TABLE `measurements` (
	`id` INT(11) NOT NULL AUTO_INCREMENT COMMENT 'Primary key of this measurement',
	`created_at` DATETIME NOT NULL DEFAULT current_timestamp() COMMENT 'Date and time when given measurement was taken',
	PRIMARY KEY (`id`) USING BTREE,
	INDEX `idx_measurements_created_at` (`created_at`) USING BTREE
)
COMMENT='Table used to store common id and creation date for all remaining data tables.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=INNODB;

CREATE TABLE `boiler_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`boiler_temperature` DECIMAL(5,2) NOT NULL COMMENT 'Current temperature of the boiler expressed in Celsius degrees (0-85)',
	`boiler_setting` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Setting of the boiler temperature expressed in Celsius degrees (60-85)',
	`boiler_status` VARCHAR(50) NOT NULL COMMENT 'One of predefined boiler statuses reported by Brager' COLLATE 'utf8mb4_uca1400_ai_ci',
	`boiler_pump_status` VARCHAR(50) NOT NULL COMMENT 'Status of the boiler pump (Włączone or Wyłączone)' COLLATE 'utf8mb4_uca1400_ai_ci',
	`outdoor_temperature` DECIMAL(5,2) NOT NULL COMMENT 'Outdoor temperature expressed in Celsius degrees',
	`boiler_hysteresis` TINYINT(3) UNSIGNED NULL DEFAULT NULL COMMENT 'Setting of boiler hysteresis expressed in Celsius degrees (5-20)',
	`generated_energy_amount` DECIMAL(10,3) NULL DEFAULT NULL COMMENT 'Total amount of energy generated expressed in kWh',
	`max_power_operating_time` MEDIUMINT(8) UNSIGNED NULL DEFAULT NULL COMMENT 'Total operating time on maximum power expressed in hours',
	`medium_power_operating_time` MEDIUMINT(8) UNSIGNED NULL DEFAULT NULL COMMENT 'Total operating time on medium power expressed in hours',
	`min_power_operating_time` MEDIUMINT(8) UNSIGNED NULL DEFAULT NULL COMMENT 'Total operating time on minimum power expressed in hours',
	`standby_time` MEDIUMINT(8) UNSIGNED NULL DEFAULT NULL COMMENT 'Total standby time expressed in hours',
	`boiler_efficiency` TINYINT(3) UNSIGNED NULL DEFAULT NULL COMMENT 'Boiler thermal efficiency expressed in percent (70-90)',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_boiler_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store boiler related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;

CREATE TABLE `burner_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`burner_power` DECIMAL(5,2) NOT NULL COMMENT 'Current power of the burner expressed in kW (0-30)',
	`flame_brightness` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Current flame brightness expressed in percent (0-100)',
	`blower_efficiency` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Current blower efficiency expressed in percent (0-100)',
	`blower_max_efficiency` TINYINT(3) UNSIGNED NULL DEFAULT NULL COMMENT 'Setting of maximum power for blower efficiency expressed in percent (22-60)',
	`blower_status` VARCHAR(50) NULL DEFAULT NULL COMMENT 'Status of the blower (Włączone or Wyłączone)' COLLATE 'utf8mb4_uca1400_ai_ci',
	`ignition_count` MEDIUMINT(8) UNSIGNED NULL DEFAULT NULL COMMENT 'Total number of all burner ignitions from the beginning',
	`max_burner_power` DECIMAL(5,2) NULL DEFAULT NULL COMMENT 'Setting of maximum burner power expressed in kW (21-30)',
	`feeder_temperature` DECIMAL(5,2) NULL DEFAULT NULL COMMENT 'Current temperature of the feeder expressed in Celsius degrees (0-80)',
	`feeder_operating_time` INT(11) UNSIGNED NULL DEFAULT NULL COMMENT 'Total feeder operating time expressed in minutes',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_burner_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store burner related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;

CREATE TABLE `dhw_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`dhw_temperature` DECIMAL(5,2) NOT NULL DEFAULT '0.00' COMMENT 'Current temperature of domestic hot water expressed in Celsius degrees (0-70)',
	`dhw_setting` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Setting of domestic hot water temperature expressed in Celsius degrees (30-70)',
	`dhw_pump_status` VARCHAR(50) NOT NULL COMMENT 'Status of domestic hot water pump (Włączone or Wyłączone)' COLLATE 'utf8mb4_uca1400_ai_ci',
	`dhw_operating_mode` VARCHAR(50) NOT NULL COMMENT 'Setting for one of the predefined domestic hot water operating modes' COLLATE 'utf8mb4_uca1400_ai_ci',
	`dhw_hysteresis` TINYINT(3) UNSIGNED NULL DEFAULT NULL COMMENT 'Setting of domestic hot water hysteresis expressed in Celsius degrees (1-15)',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_dhw_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store DHW (domestic hot water) related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;

CREATE TABLE `fuel_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`fuel_level` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Current fuel level expressed in percent (0-100)',
	`burned_fuel_amount` MEDIUMINT(8) UNSIGNED NOT NULL COMMENT 'Total amount of burned fuel from the beginning expressed in kg',
	`burned_fuel_in_24h` DECIMAL(5,2) NOT NULL COMMENT 'The amount of burned fuel in last 24h expressed in kg',
	`feeder_efficiency` DECIMAL(5,2) NULL DEFAULT NULL COMMENT 'Setting for feeder efficiency expressed in kg/h (8.0-22.0)',
	`fuel_caloric_value` DECIMAL(5,2) NULL DEFAULT NULL COMMENT 'Setting of caloric value of fuel expressed in kWh/kg (4.6-5.2)',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_fuel_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store fuel related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;

CREATE TABLE `fuel_refills` (
	`entry_id` INT(11) NOT NULL AUTO_INCREMENT COMMENT 'Primary key of this entry',
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`previous_fuel_level` TINYINT(3) UNSIGNED NOT NULL COMMENT 'The fuel level before refilling fuel tank expressed in percent (0-100)',
	`refill_date` DATETIME NOT NULL DEFAULT current_timestamp() COMMENT 'Date and time when the fuel tank was refilled to 100%',
	PRIMARY KEY (`entry_id`) USING BTREE,
	INDEX `FK_fuel_refills` (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_fuel_refills` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store basic information about refilling fuel based on the data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=INNODB;

CREATE TABLE `return_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`return_temperature` DECIMAL(5,2) NOT NULL COMMENT 'Current temperature of the flow return expressed in Celsius degrees (0-85)',
	`return_pump_status` VARCHAR(50) NOT NULL COMMENT 'Status of the return pump (Włączone or Wyłączone)' COLLATE 'utf8mb4_uca1400_ai_ci',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_return_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store return flow related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;

CREATE TABLE `valve_params` (
	`measurement_id` INT(11) NOT NULL DEFAULT '0' COMMENT 'Foreign key of related measurement id',
	`valve_temperature` DECIMAL(5,2) NOT NULL COMMENT 'Current temperature of the mixing valve expressed in Celsius degrees (0-85)',
	`valve_setting` TINYINT(3) UNSIGNED NOT NULL COMMENT 'Setting of the mixing valve temperature expressed in Celsius degrees (20-75 or 0 when disabled or in weather-based mode)',
	`valve_pump_status` VARCHAR(50) NOT NULL COMMENT 'Status of the mixing valve pump (Włączone or Wyłączone)' COLLATE 'utf8mb4_uca1400_ai_ci',
	`valve_operating_mode` VARCHAR(50) NOT NULL COMMENT 'Setting for one of the predefined mixing valve operating modes' COLLATE 'utf8mb4_uca1400_ai_ci',
	PRIMARY KEY (`measurement_id`) USING BTREE,
	CONSTRAINT `FK_valve_params` FOREIGN KEY (`measurement_id`) REFERENCES `measurements` (`id`) ON UPDATE NO ACTION ON DELETE CASCADE
)
COMMENT='This table is used to store mixing valve related data collected from Brager Connect application.'
COLLATE='utf8mb4_uca1400_ai_ci'
ENGINE=InnoDB;
